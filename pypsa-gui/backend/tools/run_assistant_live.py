"""Scripted conversations with the in-app assistant on a real Claude model.

Owner decision ASSISTANT-TEST-1. Manual only, never a merge gate. A script
plays the user (fixed questions, fixed card decisions); every model request
goes through tools/live_spend.py, so one dollar cap holds across runs. The key
is read from PROBE_ANTHROPIC_KEY into the SDK client only: it is never put in
the environment, printed or written.

    python tools/run_assistant_live.py --count                 # free: token counts only
    python tools/run_assistant_live.py --cap-usd <usd> [--only ID ...] [--model M]

Transcripts go to the folder of the spend file, outside the repository.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time

os.environ["PYPSA_GUI_HARNESS_RUNNER"] = "0"  # no model call but the turn's own
os.environ["PYPSA_GUI_DREAM_WORKER"] = "0"
os.environ.pop("ANTHROPIC_API_KEY", None)
BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from tests import qa_support  # noqa: E402 — pins the sandbox before main is imported
from harness.providers.anthropic import AnthropicProvider  # noqa: E402
from services import chat_service, chat_tools  # noqa: E402
from services.pypsa_service import PyPSAService  # noqa: E402
from tools.live_spend import CapReached, Ledger, MeteredClient, spend_file  # noqa: E402

SCENARIOS = pathlib.Path(__file__).with_name("assistant_live_scenarios.json")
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
    scenario: dict, sdk, ledger, model: str, count_only: bool, tag: str, record: dict
) -> None:
    web = qa_support.client()
    name = f"live_{scenario['id']}_{tag}".replace("-", "_")
    made = web.post(
        f"/api/projects/from_template/{scenario['template']}", params={"name": name}
    )
    if made.status_code != 200:
        raise RuntimeError(
            f"template {scenario['template']}: {made.status_code} {made.text[:300]}"
        )
    binding = PyPSAService.bind_request_context(qa_support.session_context())
    cell = PyPSAService.bind_turn_cell()
    chat_tools.set_acting_user(qa_support.user().id)
    session = chat_service.ChatSession(model=model)
    chat_tools.set_chat_session(session)
    metered = (_CountOnly if count_only else MeteredClient)(
        sdk, ledger, case=scenario["id"]
    )
    provider = AnthropicProvider(metered)
    record.update(
        {
            "id": scenario["id"],
            "template": scenario["template"],
            "reader": scenario["reader"],
            "step": scenario["step"],
            "model": model,
            "project": name,
            "turns": [],
        }
    )
    try:
        if scenario.get("presolve"):
            _solve(session)
        record["tables_before"] = _tables()
        last_usage: dict = {}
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
                    session.record_decision(data["confirmation_token"], out["decide"])
                if event == "turn_done":
                    usage = data.get("usage") or {}
                    out["usage"] = {
                        k: usage.get(k, 0) - last_usage.get(k, 0) for k in usage
                    }
                    last_usage = dict(usage)
            if count_only or any(e == "error" for e, _ in out["events"]):
                break
        record["tables_after"] = _tables()
    finally:
        record["api_usage"] = metered.reported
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
    for app_key, api_key in pairs:
        app = sum(t.get("usage", {}).get(app_key, 0) for t in record["turns"])
        api = sum(int(r.get(api_key) or 0) for r in record["api_usage"])
        if app != api:
            return f"{record['id']}: {app_key} app {app} != API {api}"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--count", action="store_true", help="free token counts of each first request"
    )
    parser.add_argument(
        "--cap-usd", type=float, default=0.0, help="hard cap over the whole spend file"
    )
    parser.add_argument("--model", default="claude-sonnet-5")
    parser.add_argument("--only", nargs="*", help="scenario ids")
    parser.add_argument("--tag", default=time.strftime("%m%d%H%M%S", time.gmtime()))
    args = parser.parse_args()
    if not args.count and not 0 < args.cap_usd <= 35:
        parser.error("a paid run requires --cap-usd above zero and at most 35 USD")
    key = os.environ.get("PROBE_ANTHROPIC_KEY")
    if not key:
        parser.error("PROBE_ANTHROPIC_KEY is not set")
    import anthropic

    # A repeat by the SDK would be sent without its own reservation.
    sdk = anthropic.Anthropic(api_key=key, max_retries=0)
    ledger = Ledger(args.cap_usd or 0.01)
    out_dir = spend_file().parent / "runs" / args.tag
    out_dir.mkdir(parents=True, exist_ok=True)
    scenarios = [
        s
        for s in json.loads(SCENARIOS.read_text())["scenarios"]
        if not args.only or s["id"] in args.only
    ]
    for scenario in scenarios:
        record: dict = {}
        try:
            play(scenario, sdk, ledger, args.model, args.count, args.tag, record)
        except CapReached as stop:
            print(f"STOP before send: {stop}")
            return 2
        finally:  # a conversation that broke half-way was paid for: keep what there is
            (out_dir / f"{scenario['id']}.json").write_text(
                json.dumps(record, indent=1, default=str)
            )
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
