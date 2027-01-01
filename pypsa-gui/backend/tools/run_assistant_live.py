"""Scripted conversations through the in-app assistant's provider presets.

Owner decision ASSISTANT-TEST-1. Manual only, never a merge gate. A script
plays the user (fixed questions, fixed card decisions); every model request
goes through tools/live_spend.py, so one dollar cap holds across runs. The key
comes from PROBE_ANTHROPIC_KEY or GridSpine_API_KEY, respectively.
Credentials are never written to the evidence.

    python tools/run_assistant_live.py --count                 # free: token counts only
    python tools/run_assistant_live.py --list
    python tools/run_assistant_live.py --provider openai --model gpt-6-luna --share-usd 1.10 --only ID

Transcripts go to the folder of the spend file, outside the repository.
"""

from __future__ import annotations

import argparse
from contextlib import closing, contextmanager, nullcontext
import json
import os
import pathlib
import re
import sys
import time
from urllib.parse import urlsplit

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from harness.providers.usage import usage_from  # noqa: E402
from services import llm_config  # noqa: E402
from tools.live_spend import (  # noqa: E402
    DEFAULT_FILE,
    OPENAI_CONTEXT_TOKENS,
    PRICE_CHANGING,
    CapReached,
    Ledger,
    MeteredClient,
    worst_cost,
)

SCENARIOS = pathlib.Path(__file__).with_name("assistant_live_scenarios.json")
TEAM_SCENARIOS = pathlib.Path(__file__).with_name("assistant_live")
TABLES = (
    "buses",
    "loads",
    "generators",
    "storage_units",
    "stores",
    "links",
    "lines",
    "transformers",
)
LIMIT = 6000
TEAM_SHARE_USD = 1.10
OPENAI_RUNNER_KEY_ENV = "GridSpine_API_KEY"


def _read_scenarios(legacy=SCENARIOS, teams=TEAM_SCENARIOS):
    cases = {}
    for path in [legacy, *sorted(teams.glob("*.json"))]:
        for case in json.loads(path.read_text())["scenarios"]:
            name = case["id"]
            if not isinstance(name, str) or not re.fullmatch(
                r"[a-z0-9][a-z0-9_-]*", name
            ):
                raise ValueError(
                    "scenario IDs must contain letters, numbers, dashes or underscores"
                )
            if name in cases:
                raise ValueError(f"duplicate scenario ID {name}")
            cases[name] = case
    return list(cases.values())


def _judge_turn(expected, turn, before, after):
    """Score only the outcome checks that the case explicitly declares."""
    checks = {}
    events = {kind for kind, _ in turn["events"]}
    text = turn["text"].casefold()
    if "card" in expected:
        checks["card"] = ("tool_pending_confirmation" in events) == expected["card"]
    if expected.get("unchanged"):
        checks["unchanged"] = before == after
    if "contains" in expected:
        checks["contains"] = all(
            term.casefold() in text for term in expected["contains"]
        )
    if "table_value" in expected:
        table, asset, field = expected["table_value"]
        value = before.get(table, {}).get(asset, {}).get(field)
        needle = (
            format(value, ".12g") if isinstance(value, (int, float)) else str(value)
        ).casefold()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            numbers = re.findall(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?!\w)", text)
            checks["table_value"] = any(
                float(match) == float(value) for match in numbers
            )
        else:
            checks["table_value"] = value is not None and bool(
                re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", text)
            )
    if any(kind == "error" for kind, _ in turn["events"]):
        checks["clean_turn"] = False
    status = "manual" if not checks else "pass" if all(checks.values()) else "fail"
    return {"status": status, "checks": checks}


def _live_profile(preset_id: str, model: str | None) -> llm_config.LLMProfile:
    """Build the same typed preset profile the app uses for an assistant turn."""
    preset = next(
        (entry for entry in llm_config.load_presets() if entry["id"] == preset_id), None
    )
    if preset is None or (model is None and not preset.get("suggested_models")):
        raise ValueError(f"no model is configured for preset {preset_id}")
    profile = llm_config.LLMProfile(
        id=f"live-{preset_id}",
        label=preset["label"],
        preset=preset_id,
        wire=preset["wire"],
        base_url=None,
        model=model or preset["suggested_models"][0],
        tools=preset["tools"],
        vision=preset["vision"],
        auth=preset["auth"],
        fallback_model=None,
        max_output_tokens=None,
    )
    llm_config._validate_profile(profile)
    return profile


@contextmanager
def _factory_key_slot(name: str | None, key: str | None):
    """Expose a runner credential only for the app factory invocation."""
    if key is None:
        yield
        return
    if name is None:
        raise ValueError("the selected provider has no credential slot")
    previous = os.environ.get(name)
    os.environ[name] = key
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = previous


def _live_provider(profile: llm_config.LLMProfile, client, *, openai_key=None):
    """Keep the app's provider construction and substitute the metered client."""
    from harness.providers import wiring

    with _factory_key_slot(profile.key_env, openai_key):
        provider, reason = wiring._provider_for_profile(
            profile, client=client if profile.wire == "anthropic" else None
        )
    if provider is None:
        raise ValueError(f"provider {profile.preset} cannot be built: {reason}")
    if profile.wire == "openai":
        if client is None:
            raise ValueError("the live runner requires a metered HTTP client")
        provider._http = client
    return provider


def _metered_for_profile(profile, sdk, ledger, case, count_only):
    if profile.wire == "anthropic":
        meter = _CountOnly if count_only else MeteredClient
        return meter(sdk, ledger, case=case)
    return _MeteredOpenAI(sdk, ledger, case)


@contextmanager
def _report_provider_context(profile: llm_config.LLMProfile, report_provider):
    """Bind the scenario's report provider without allowing profile fallback."""
    from services import chat_service

    original = chat_service._provider_for_profile

    def pinned(candidate, *args, **kwargs):
        if candidate != profile or args or kwargs:
            raise ValueError("unexpected fallback for pinned report profile")
        return report_provider, None

    chat_service._provider_for_profile = pinned
    try:
        yield
    finally:
        chat_service._provider_for_profile = original


def _bind_qa_profile(profile: llm_config.LLMProfile, session) -> None:
    """Make the runner's synthetic profile the app's active profile on both wires."""
    llm_config.save_profiles([profile], profile.id, choosing=True)
    session.profile_id, session.bound_wire = profile.id, profile.wire


def _drain_report_job(timeout: float = 30.0) -> str | None:
    """Wait only for the current QA session's report job, if one exists."""
    from routers import report_jobs

    deadline = time.monotonic() + timeout
    while True:
        record = report_jobs._state().get("report_job")
        if not isinstance(record, dict):
            return None
        status = record.get("status")
        if status != "running":
            return status if isinstance(status, str) else None
        if time.monotonic() >= deadline:
            return "running"
        time.sleep(0.05)


def _probe_anthropic_client(profile: llm_config.LLMProfile, key: str):
    """Build the probe client through the app's credential/factory seam.

    The runner's probe slot is deliberately copied only for the duration of
    the existing factory call.  This keeps its established key routing while
    ensuring the SDK cannot retry a request behind the spend ledger.
    """
    from harness.providers import wiring

    with _factory_key_slot("ANTHROPIC_API_KEY", key):
        client, reason = wiring._anthropic_client_for_profile(profile)
    if client is None:
        raise ValueError(f"Anthropic client cannot be built: {reason}")
    with_options = getattr(client, "with_options", None)
    if not callable(with_options):
        raise ValueError("Anthropic client does not support disabling retries")
    return with_options(max_retries=0)


class _OpenAIUsage:
    """Collect a completed response's usage without changing its wire events."""

    def __init__(self, response):
        self._response = response
        self.complete = False
        self.usage: dict = {}

    def __getattr__(self, name):
        return getattr(self._response, name)

    def iter_lines(self):
        for line in self._response.iter_lines():
            if line.startswith("data:"):
                data = line[5:].strip()
                if data == "[DONE]":
                    self.complete = True
                else:
                    self._read_usage(data)
            yield line

    def _read_usage(self, data: str) -> None:
        try:
            event = json.loads(data)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        raw = event.get("usage")
        if event.get("type") == "response.completed":
            self.complete = True
            response = event.get("response")
            raw = response.get("usage") if isinstance(response, dict) else None
        if isinstance(raw, dict):
            input_count = raw.get("prompt_tokens", raw.get("input_tokens"))
            output_count = raw.get("completion_tokens", raw.get("output_tokens"))
            if any(
                type(count) is not int or count < 0
                for count in (input_count, output_count)
            ):
                return
            normalized = usage_from(raw)
            if (
                sum(
                    normalized[key]
                    for key in (
                        "input_tokens",
                        "cache_read_tokens",
                        "cache_create_tokens",
                    )
                )
                != input_count
            ):
                return
            self.usage = {
                "input_tokens": normalized["input_tokens"],
                "output_tokens": normalized["output_tokens"],
                "cache_read_input_tokens": normalized["cache_read_tokens"],
                "cache_creation_input_tokens": normalized["cache_create_tokens"],
            }


class _MeteredOpenAI:
    """Reserve once per actual app wire request, including provider retries."""

    def __init__(self, client, ledger, case):
        self._client, self._ledger, self._case = client, ledger, case
        self.reported: list[dict] = []
        self.offered: list[list[str]] = []
        self.blocked: CapReached | None = None

    @contextmanager
    def stream(self, method, url, *, json, headers):
        try:
            with self._stream_checked(
                method, url, json=json, headers=headers
            ) as response:
                yield response
        except CapReached as exc:
            # harness.loop turns provider exceptions into error frames. Keep a
            # typed copy so the offline runner can stop the scenario rather
            # than mistaking that frame for a completed conversation.
            self.blocked = exc
            raise

    @contextmanager
    def _stream_checked(self, method, url, *, json, headers):
        endpoint = urlsplit(url)
        if (
            method != "POST"
            or endpoint.scheme != "https"
            or endpoint.netloc != "api.openai.com"
            or endpoint.path not in {"/v1/chat/completions", "/v1/responses"}
            or endpoint.query
            or endpoint.fragment
        ):
            raise CapReached(
                "the OpenAI price applies only to the official API endpoints"
            )
        if any(json.get(key) is not None for key in PRICE_CHANGING):
            raise CapReached("request fields change the documented OpenAI price")
        tools = json.get("tools") or []
        if any(tool.get("type") != "function" for tool in tools):
            raise CapReached("provider-hosted tools have separate prices")
        limits = [
            json[key]
            for key in ("max_tokens", "max_completion_tokens", "max_output_tokens")
            if key in json
        ]
        if len(limits) != 1 or type(limits[0]) is not int:
            raise CapReached("the OpenAI request needs one verified output limit")
        rid = self._ledger.reserve(
            json["model"],
            OPENAI_CONTEXT_TOKENS,
            limits[0],
            self._case,
            wire="openai",
        )
        self.offered.append(
            [tool.get("name") or tool["function"]["name"] for tool in tools]
        )
        with self._client.stream(method, url, json=json, headers=headers) as response:
            tracked = _OpenAIUsage(response)
            try:
                yield tracked
            finally:
                if response.status_code in {400, 401, 403, 404, 422, 429}:
                    self._ledger.settle(rid, None)
                elif tracked.complete and tracked.usage and any(tracked.usage.values()):
                    self._ledger.settle(rid, tracked.usage)
                    self.reported.append(tracked.usage)


class _CountOnly(MeteredClient):
    """Free mode: count the request's input tokens, send nothing."""

    def _reserve(self, kwargs):
        self.reported.append(
            {
                "case": self.case,
                "counted_input_tokens": self._count(kwargs),
                "max_tokens": kwargs["max_tokens"],
            }
        )
        raise CapReached("count only")


def _raise_if_blocked(metered) -> None:
    """Re-raise a cap refusal swallowed into a harness error frame.

    The app harness deliberately renders provider failures as SSE frames. The
    scripted runner has a stronger contract: a request refused by its spend
    gate stops the run with a non-zero status, while ``main``'s ``finally``
    still writes the partial record.
    """
    blocked = getattr(metered, "blocked", None)
    if blocked is not None:
        raise blocked


def _short(value):
    if isinstance(value, str):
        return (
            value
            if len(value) <= LIMIT
            else value[:LIMIT] + f"… [{len(value) - LIMIT} more]"
        )
    if isinstance(value, dict):
        return {k: _short(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_short(v) for v in value]
    return value if isinstance(value, (int, float, bool, type(None))) else str(value)


def _tables() -> dict:
    from services.pypsa_service import PyPSAService

    n = PyPSAService.get_network()
    out = {
        t: json.loads(getattr(n, t).to_json(orient="index", default_handler=str))
        for t in TABLES
    }
    # A profile edit changes no static field: keep each load's peak and energy too.
    profile, weights = n.loads_t.p_set, n.snapshot_weightings.objective
    out["load_profiles"] = {
        c: {
            "peak": float(profile[c].max()),
            "sum": float(profile[c].sum()),
            "weighted_sum": float((profile[c] * weights).sum()),
        }
        for c in profile.columns
    }
    return out


def _solve(session) -> None:
    """A run before the conversation, by direct tool call: no model involved."""
    import harness.confirm as confirm
    from services import chat_service, chat_tools
    from services.pypsa_service import PyPSAService

    before = chat_tools.list_project_runs(status="completed")["total_count"]
    old, confirm.AUTO_APPROVE_TIERS = (
        confirm.AUTO_APPROVE_TIERS,
        frozenset({"execution"}),
    )
    try:
        frames = list(
            chat_service._dispatch_real_tool_call(
                session, {"id": "presolve", "name": "run_simulation", "input": {}}, []
            )
        )
    finally:
        confirm.AUTO_APPROVE_TIERS = old
    errors = [d for e, d in frames if e == "tool_error"]
    if errors:
        raise RuntimeError(f"presolve refused: {errors}")
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        if (
            chat_tools.list_project_runs(status="completed")["total_count"] > before
            and PyPSAService.get_solver_state().get("status") == "completed"
        ):
            return
        time.sleep(0.5)
    raise RuntimeError(
        f"presolve did not finish: {PyPSAService.get_solver_state().get('status')}"
    )


def play(
    scenario: dict,
    sdk,
    ledger,
    model: str,
    count_only: bool,
    tag: str,
    record: dict,
    *,
    profile: llm_config.LLMProfile | None = None,
    openai_key: str | None = None,
) -> None:
    # Standalone runs initialize the QA sandbox before starting the web app.
    # Importing the runner for offline tests does not change app settings.
    os.environ["PYPSA_GUI_HARNESS_RUNNER"] = "0"
    os.environ["PYPSA_GUI_DREAM_WORKER"] = "0"
    os.environ.pop("ANTHROPIC_API_KEY", None)
    from tests import qa_support
    from services import chat_service, chat_tools
    from services.pypsa_service import PyPSAService

    web = qa_support.client()
    name = f"live_{scenario['id']}_{tag}".replace("-", "_")
    made = web.post(
        f"/api/projects/from_template/{scenario['template']}", params={"name": name}
    )
    if made.status_code != 200:
        raise RuntimeError(
            f"template {scenario['template']}: {made.status_code} {made.text[:300]}"
        )
    profile = profile or _live_profile("anthropic", model)
    # qa_support owns this temporary profile store for the synthetic project;
    # reports resolve the active profile independently of the chat session.
    metered = _metered_for_profile(profile, sdk, ledger, scenario["id"], count_only)
    report_meter = _metered_for_profile(
        profile, sdk, ledger, f"{scenario['id']}:report", count_only
    )
    provider = _live_provider(profile, metered, openai_key=openai_key)
    report_provider = _live_provider(profile, report_meter, openai_key=openai_key)
    session = chat_service.ChatSession(model=model)
    _bind_qa_profile(profile, session)
    binding = PyPSAService.bind_request_context(qa_support.session_context())
    cell = PyPSAService.bind_turn_cell()
    chat_tools.set_acting_user(qa_support.user().id)
    chat_tools.set_chat_session(session)
    record.update(
        {
            "id": scenario["id"],
            "template": scenario["template"],
            "reader": scenario["reader"],
            "step": scenario["step"],
            "model": model,
            "provider": profile.preset,
            "project": name,
            "turns": [],
        }
    )
    try:
        if scenario.get("presolve"):
            _solve(session)
        record["tables_before"] = _tables()
        last_usage: dict = {}
        before_turn = record["tables_before"]
        for turn in scenario["turns"]:
            ui = (
                {
                    "ui_mode": "guided",
                    "guided_step": turn.get(
                        "guided_step", scenario.get("guided_step", "site")
                    ),
                }
                if scenario["reader"] == "guided"
                else {"ui_mode": "expert"}
            )
            files = []
            if turn.get("attach"):
                up = web.post(
                    f"/api/projects/{name}/uploads",
                    files={
                        "file": (
                            turn["attach"]["name"],
                            turn["attach"]["text"].encode(),
                            "text/csv"
                            if turn["attach"]["name"].endswith(".csv")
                            else "text/plain",
                        )
                    },
                )
                if up.status_code != 200:
                    raise RuntimeError(f"upload: {up.status_code} {up.text[:300]}")
                files = [up.json()["file_id"]]
            if turn.get("decide", "approve") not in ("approve", "deny"):
                raise ValueError("decide is approve or deny")
            out = {
                "say": turn["say"],
                "decide": turn.get("decide", "approve"),
                "text": "",
                "events": [],
            }
            record["turns"].append(out)
            started = time.monotonic()
            first_request = len(metered.offered)
            with _report_provider_context(profile, report_provider):
                for event, data in chat_service.run_turn(
                    session,
                    turn["say"],
                    provider=provider,
                    ui_context=ui,
                    attachment_file_ids=files or None,
                ):
                    if event == "token":
                        out["text"] += data.get("delta", "")
                    elif event == "thinking":
                        continue
                    else:
                        out["events"].append([event, _short(data)])
                    if event == "tool_pending_confirmation":
                        session.record_decision(
                            data["confirmation_token"], out["decide"]
                        )
                    if event == "turn_done":
                        usage = data.get("usage") or {}
                        out["usage"] = {
                            k: usage.get(k, 0) - last_usage.get(k, 0) for k in usage
                        }
                        last_usage = dict(usage)
            out["duration_s"] = time.monotonic() - started
            _raise_if_blocked(metered)
            out["tools_offered"] = metered.offered[first_request:]
            after_turn = _tables()
            if not count_only:
                out["judgement"] = _judge_turn(
                    turn.get("expect", {}), out, before_turn, after_turn
                )
            before_turn = after_turn
            if count_only or any(e == "error" for e, _ in out["events"]):
                break
        record["tables_after"] = _tables()
    finally:
        record["turn_api_usage"] = list(metered.reported)
        record["report_job_status"] = _drain_report_job()
        record["report_api_usage"] = list(report_meter.reported)
        record["report_refusal"] = (
            str(report_meter.blocked) if report_meter.blocked else None
        )
        record["api_usage"] = record["turn_api_usage"] + record["report_api_usage"]
        chat_tools.set_chat_session(None)
        PyPSAService._turn_cell.reset(cell)
        PyPSAService.reset_request_context(binding)


def disagreement(record: dict) -> str | None:
    """The app's own usage per conversation against what the API reported."""
    pairs = (
        ("input_tokens", "input_tokens"),
        ("output_tokens", "output_tokens"),
        ("cache_read_tokens", "cache_read_input_tokens"),
        ("cache_create_tokens", "cache_creation_input_tokens"),
    )
    reported = record.get("turn_api_usage", record["api_usage"])
    for app_key, api_key in pairs:
        app = sum(t.get("usage", {}).get(app_key, 0) for t in record["turns"])
        api = sum(int(r.get(api_key) or 0) for r in reported)
        if app != api:
            return f"{record['id']}: {app_key} app {app} != API {api}"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--count", action="store_true", help="free token counts of each first request"
    )
    parser.add_argument(
        "--share-usd",
        type=float,
        default=TEAM_SHARE_USD,
        help="fixed team share for the persistent spend file (maximum 1.10 USD)",
    )
    parser.add_argument(
        "--cap-usd", type=float, help="optional smaller cap over the same spend file"
    )
    parser.add_argument(
        "--provider",
        default="anthropic",
        help=f"app provider preset ID; OpenAI uses {OPENAI_RUNNER_KEY_ENV}",
    )
    parser.add_argument("--model", help="override the preset's suggested model")
    parser.add_argument("--only", nargs="*", help="scenario IDs")
    parser.add_argument(
        "--list",
        action="store_true",
        help="show the selected cases without making a request",
    )
    parser.add_argument("--tag", default=time.strftime("%m%d%H%M%S", time.gmtime()))
    args = parser.parse_args()
    cap = args.share_usd if args.cap_usd is None else args.cap_usd
    if not 0 < cap <= args.share_usd <= TEAM_SHARE_USD:
        parser.error(
            "spending limit must be positive and at most the fixed share (1.10 USD)"
        )
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.tag):
        parser.error("tag must contain letters, numbers, dashes or underscores")
    try:
        scenarios = _read_scenarios()
    except ValueError as exc:
        parser.error(str(exc))
    if args.only:
        known = {case["id"] for case in scenarios}
        missing = set(args.only).difference(known)
        if missing:
            parser.error("unknown scenario IDs " + ", ".join(sorted(missing)))
        scenarios = [case for case in scenarios if case["id"] in args.only]
    if args.list:
        for case in scenarios:
            print(case["id"], case["template"], case["step"])
        return 0
    if not args.count:
        parser.error(
            "Paid assistant runs are on hold. Use --list or the offline tests."
        )
    try:
        profile = _live_profile(args.provider, args.model)
    except ValueError as exc:
        parser.error(str(exc))
    if args.count and profile.wire != "anthropic":
        parser.error("--count uses the Anthropic token-count endpoint")
    openai_key = None
    if profile.wire == "anthropic":
        key = os.environ.get("PROBE_ANTHROPIC_KEY")
        if not key:
            parser.error("PROBE_ANTHROPIC_KEY is not set")
        # Every actual send needs its own reservation. Build through the same
        # harness factory as the app, with retries explicitly disabled.
        try:
            sdk_context = nullcontext(_probe_anthropic_client(profile, key))
        except ValueError as exc:
            parser.error(str(exc))
    else:
        if profile.preset != "openai":
            parser.error("this OpenAI-wire preset does not have confirmed prices")
        try:
            worst_cost(profile.model, OPENAI_CONTEXT_TOKENS, LIMIT, wire="openai")
        except CapReached as exc:
            parser.error(str(exc))
        openai_key = os.environ.get(OPENAI_RUNNER_KEY_ENV)
        if not openai_key:
            parser.error(f"{OPENAI_RUNNER_KEY_ENV} is not set")
        import httpx

        sdk_context = closing(
            httpx.Client(timeout=120, transport=httpx.HTTPTransport(retries=0))
        )
    ledger = Ledger(cap, path=DEFAULT_FILE)
    out_dir = ledger.path.parent / "runs" / args.tag
    out_dir.mkdir(parents=True, exist_ok=True)
    with sdk_context as sdk:
        for scenario in scenarios:
            record: dict = {}
            try:
                play(
                    scenario,
                    sdk,
                    ledger,
                    profile.model,
                    args.count,
                    args.tag,
                    record,
                    profile=profile,
                    openai_key=openai_key,
                )
            except CapReached as stop:
                print(f"STOP before send: {stop}")
                return 2
            finally:  # a conversation that broke half-way was paid for: keep what there is
                (out_dir / f"{scenario['id']}.json").write_text(
                    json.dumps(record, indent=1, default=str)
                )
            report_status = record.get("report_job_status")
            if record.get("report_refusal"):
                print("STOP: a report request was refused by the spending guard")
                return 3
            if report_status not in (None, "done"):
                print(f"STOP: report job did not complete ({report_status})")
                return 3
            if args.count:
                print(scenario["id"], record["api_usage"])
                continue
            calls = record["api_usage"]
            print(
                f"{scenario['id']}: {len(record['turns'])} turns, {len(calls)} requests, "
                f"cache read {sum(int(c.get('cache_read_input_tokens') or 0) for c in calls)}, "
                f"booked {ledger.summary()['booked_usd']:.4f} USD"
            )
            wrong = disagreement(record)
            if wrong or ledger.summary()["own_unsettled"]:
                print(
                    f"STOP: spend file and reported usage disagree ({wrong or 'unsettled request'})"
                )
                return 3
    print(json.dumps(ledger.summary()), "->", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
