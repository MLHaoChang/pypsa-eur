"""One dollar cap for paid Claude calls, shared by every process of a live run.

Owner decision ASSISTANT-TEST-1. Every request is reserved against one spend
file before it is sent, at the worst price it could cost, and settled to the
usage the API reports. A request that would pass the cap is refused before
send. The file lives outside the repository and holds no key and no text.

Prices: https://platform.claude.com/docs/en/about-claude/pricing (read
2026-12-31), USD per million tokens = nanodollars per token * 1000.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

# nanodollars per token: input, 5-minute cache write, 1-hour cache write, cache read, output
RATES: dict[str, tuple[int, int, int, int, int]] = {
    "claude-sonnet-5": (2000, 2500, 4000, 200, 10000),
    "claude-sonnet-5-6": (2000, 2500, 4000, 100, 10000),
    "claude-opus-5": (5000, 6250, 10000, 500, 25000),
    "claude-opus-5-6": (4000, 5000, 8000, 200, 20000),
    # Prompts up to 100,000 tokens; a longer prompt is refused (other prices).
    "claude-haiku-5-5": (100, 125, 200, 10, 500),
}
# Standard rates, USD nanodollars per token. Read 2027-01-01 on the official
# https://developers.openai.com/api/docs/models/<model> pages listed below.
# Each row is uncached input, cache writes, cached input, output.
OPENAI_RATES = {
    "gpt-6-astra": (10_000, 12_500, 1_000, 50_000),
    "gpt-6.1-sol": (2_000, 2_500, 100, 10_000),
    "gpt-6-sol": (2_000, 2_500, 200, 10_000),
    "gpt-6-luna": (100, 125, 10, 500),
}
OPENAI_CONTEXT_TOKENS = 1_050_000
OPENAI_OUTPUT_TOKENS = 128_000
OPENAI_LONG_PROMPT = 272_000
HAIKU_PROMPT_LIMIT = 100_000
SEARCH_NANO = 10_000_000  # web search: 10 USD per 1,000
_PROCESS_NONCE = uuid.uuid4().hex
# Request fields that change the price list; none is used by the app's chat.
PRICE_CHANGING = ("speed", "inference_geo", "service_tier")
REPO = Path(__file__).resolve().parents[3]


class CapReached(RuntimeError):
    """The request was not sent: it could have passed the cap."""


def spend_file() -> Path:
    default = Path.home() / ".local/share/assistant-live-tests/spend.json"
    path = Path(os.environ.get("ASSISTANT_LIVE_SPEND", default)).resolve()
    if path.is_relative_to(REPO):
        raise ValueError("the spend file must be outside the repository")
    return path


def _openai_rate(model: str, input_tokens: int) -> tuple[int, int, int, int]:
    try:
        uncached, creation, cached, output = OPENAI_RATES[model]
    except KeyError as exc:
        raise CapReached(f"no confirmed OpenAI price for model {model}") from exc
    if input_tokens > OPENAI_LONG_PROMPT:
        return uncached * 2, creation * 2, cached * 2, output * 3 // 2
    return uncached, creation, cached, output


def worst_cost(
    model: str, input_tokens: int, max_tokens: int, *, wire="anthropic"
) -> int:
    if wire == "openai":
        if not 0 < max_tokens <= OPENAI_OUTPUT_TOKENS:
            raise CapReached("OpenAI request has no confirmed output bound")
        rate = _openai_rate(model, input_tokens)
        return input_tokens * max(rate[:3]) + max_tokens * rate[3]
    """Upper bound for one request: every input token written to the 1-hour cache."""
    if model not in RATES:
        raise CapReached(f"no confirmed price for model {model}")
    if model == "claude-haiku-5-5" and input_tokens > HAIKU_PROMPT_LIMIT:
        raise CapReached(
            "prompt over 100,000 tokens on Haiku 5.5 is priced differently"
        )
    rate = RATES[model]
    return input_tokens * max(rate[:4]) + max_tokens * rate[4]


def actual_cost(model: str, usage: dict, *, wire="anthropic") -> int:
    if wire == "openai":
        counts = [
            int(usage.get(key) or 0)
            for key in (
                "input_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
                "output_tokens",
            )
        ]
        rate = _openai_rate(model, sum(counts[:3]))
        return sum(tokens * nano for tokens, nano in zip(counts, rate, strict=True))
    rate = RATES[model]
    split = usage.get("cache_creation") or {}
    write_1h = int(split.get("ephemeral_1h_input_tokens") or 0)
    write_5m = int(usage.get("cache_creation_input_tokens") or 0) - write_1h
    server = usage.get("server_tool_use") or {}
    return (
        int(usage.get("input_tokens") or 0) * rate[0]
        + write_5m * rate[1]
        + write_1h * rate[2]
        + int(usage.get("cache_read_input_tokens") or 0) * rate[3]
        + int(usage.get("output_tokens") or 0) * rate[4]
        + int(server.get("web_search_requests") or 0) * SEARCH_NANO
    )


class Ledger:
    """The spend file. Every change happens under an exclusive file lock."""

    def __init__(
        self, cap_usd: float, path: Path | None = None, *, team: str, share_usd: float
    ):
        if not team or not math.isfinite(share_usd) or not 0 < cap_usd <= share_usd:
            raise ValueError("a team and a positive cap within its share are required")
        self.cap = round(cap_usd * 1e9)
        if not self.cap:
            raise ValueError("the cap must be at least one nanodollar")
        self.team = team
        self.share = round(share_usd * 1e9)
        self.path = path or spend_file()

    @classmethod
    def initialize(
        cls, share_usd: float, path: Path | None = None, *, team: str
    ) -> None:
        ledger = cls(share_usd, path, team=team, share_usd=share_usd)
        ledger.path.parent.mkdir(parents=True, exist_ok=True)
        with ledger._lock():
            state = {
                "team": team,
                "share_nano": ledger.share,
                "initialized_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "requests": [],
            }
            try:
                ledger._write(state, create=True)
            except FileExistsError:
                raise CapReached("a spend file already exists") from None

    @contextmanager
    def _lock(self):
        lock_path = self.path.with_name(f"{self.path.name}.lock")
        with lock_path.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _write(self, state: dict, *, create: bool = False):
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete=False
        ) as tmp:
            temporary = Path(tmp.name)
            try:
                json.dump(state, tmp)
                tmp.flush()
                os.fsync(tmp.fileno())
                if create:
                    os.link(temporary, self.path)
                else:
                    temporary.replace(self.path)
                directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            finally:
                temporary.unlink(missing_ok=True)

    @contextmanager
    def _locked(self, *, write=False):
        missing = (
            "an initialized spend file is required; restore the team's existing file"
        )
        if not self.path.is_file():
            raise CapReached(missing)
        with self._lock():
            try:
                state = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise CapReached(missing) from None
            if (
                not isinstance(state, dict)
                or not isinstance(state.get("initialized_at"), str)
                or not state["initialized_at"]
                or not isinstance(state.get("requests"), list)
            ):
                raise CapReached(missing)
            share = state.get("share_nano")
            if (
                state.get("team") != self.team
                or type(share) is not int
                or share != self.share
            ):
                raise CapReached("spend file team or share does not match this run")
            for row in state["requests"]:
                amount = row.get("nano") if isinstance(row, dict) else None
                if type(amount) is not int or amount < 0:
                    raise CapReached("spend file contains an invalid booked amount")
            yield state
            if write:
                self._write(state)

    def validate(self) -> None:
        with self._locked():
            pass

    @staticmethod
    def _process_id() -> str:
        return f"{os.getpid()}:{_PROCESS_NONCE}"

    @classmethod
    def _own_unsettled(cls, rows: list[dict]) -> int:
        owner = cls._process_id()
        return sum(
            not row["settled"] and row.get("process_id") == owner for row in rows
        )

    @staticmethod
    def total(state: dict) -> int:
        return sum(r["nano"] for r in state["requests"])

    def reserve(
        self,
        model: str,
        input_tokens: int,
        max_tokens: int,
        case: str,
        *,
        wire="anthropic",
    ) -> str:
        cost = worst_cost(model, input_tokens, max_tokens, wire=wire)
        with self._locked(write=True) as state:
            if self._own_unsettled(state["requests"]):
                raise CapReached("this process has an unsettled request")
            spent = self.total(state)
            cap = min(self.cap, state["share_nano"])
            if spent + cost > cap:
                raise CapReached(
                    f"cap {cap / 1e9:.2f} USD: {spent / 1e9:.4f} booked, "
                    f"this request could cost {cost / 1e9:.4f}"
                )
            rid = uuid.uuid4().hex
            state["requests"].append(
                {
                    "id": rid,
                    "case": case,
                    "model": model,
                    "wire": wire,
                    "nano": cost,
                    "reserved_nano": cost,
                    "settled": False,
                    "pid": os.getpid(),
                    "process_id": self._process_id(),
                    "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
            )
        return rid

    def settle(self, rid: str, usage: dict | None) -> None:
        """Usage from the API replaces the reservation; None means the API
        refused the request unbilled (an error status before any output)."""
        with self._locked(write=True) as state:
            row = next(r for r in state["requests"] if r["id"] == rid)
            if row["settled"]:
                return
            cost = (
                actual_cost(row["model"], usage, wire=row.get("wire", "anthropic"))
                if usage
                else 0
            )
            if cost < 0:
                raise CapReached(
                    "reported usage has a negative cost; keeping the reservation"
                )
            row.update(settled=True, usage=usage or {}, nano=cost)

    def summary(self) -> dict:
        with self._locked() as state:
            rows = state["requests"]
            cap = min(self.cap, state["share_nano"])
        keys = (
            "input_tokens",
            "cache_creation_input_tokens",
            "cache_read_input_tokens",
            "output_tokens",
        )
        return {
            "cap_usd": cap / 1e9,
            "booked_usd": sum(r["nano"] for r in rows) / 1e9,
            "requests": len(rows),
            "unsettled": sum(not r["settled"] for r in rows),
            "own_unsettled": self._own_unsettled(rows),
            "tokens": {
                k: sum(int(r.get("usage", {}).get(k) or 0) for r in rows) for k in keys
            },
        }


def _usage_dict(message) -> dict:
    usage = getattr(message, "usage", None)
    return usage.model_dump(exclude_none=True) if usage is not None else {}


class _MeteredStream:
    def __init__(self, owner, kwargs):
        self.owner, self.kwargs, self.rid, self.manager, self.stream = (
            owner,
            kwargs,
            None,
            None,
            None,
        )

    def __enter__(self):
        self.rid = self.owner._reserve(self.kwargs)
        try:
            self.manager = self.owner._client.messages.stream(**self.kwargs)
            self.stream = self.manager.__enter__()
        except Exception as exc:
            self.owner._refused(self.rid, exc)
            raise
        return self.stream

    def __exit__(self, *exc_info):
        try:
            return self.manager.__exit__(*exc_info)
        finally:
            # A cut stream keeps the whole reservation booked: until the message
            # has ended its usage is `message_start`'s, with almost no output.
            try:
                snapshot = self.stream.current_message_snapshot
                usage = _usage_dict(snapshot) if snapshot.stop_reason else {}
            except Exception:  # noqa: BLE001 — no message arrived
                usage = {}
            if usage:
                self.owner.ledger.settle(self.rid, usage)
                self.owner.reported.append({"case": self.owner.case, **usage})


class _Messages:
    def __init__(self, owner):
        self._owner = owner

    def stream(self, **kwargs):
        return _MeteredStream(self._owner, kwargs)

    def create(self, **kwargs):
        owner = self._owner
        rid = owner._reserve(kwargs)
        try:
            message = owner._client.messages.create(**kwargs)
        except Exception as exc:
            owner._refused(rid, exc)
            raise
        usage = _usage_dict(message)
        if usage:
            owner.ledger.settle(rid, usage)
            owner.reported.append({"case": owner.case, **usage})
        return message

    def count_tokens(self, **kwargs):  # free
        return self._owner._client.messages.count_tokens(**kwargs)


class MeteredClient:
    """Stands where the SDK client stands (`AnthropicProvider(client)`): the
    same `messages.stream/create/count_tokens`, each paid call behind the cap.
    Anything else the SDK offers is not reachable through it."""

    def __init__(self, client, ledger: Ledger, case: str = "", count=None):
        self._client, self.ledger, self.case = client, ledger, case
        self._count = count or self._count_with_api
        self.messages = _Messages(self)
        self.reported: list[dict] = []
        self.offered: list[list[str]] = []
        # The app harness renders provider exceptions as error frames. Runner
        # callers inspect this typed refusal to stop the scripted run.
        self.blocked: CapReached | None = None

    def _count_with_api(self, kwargs) -> int:
        keep = {
            k: kwargs[k]
            for k in ("model", "system", "tools", "messages", "thinking", "tool_choice")
            if kwargs.get(k)
        }
        return int(self._client.messages.count_tokens(**keep).input_tokens * 1.05) + 512

    def _reserve(self, kwargs) -> str:
        try:
            changed = [k for k in PRICE_CHANGING if kwargs.get(k) is not None]
            if changed or "extra_body" in kwargs or "extra_headers" in kwargs:
                raise CapReached(
                    f"request field changes the price list: {changed or 'extra_*'}"
                )
            reservation = self.ledger.reserve(
                kwargs["model"],
                self._count(kwargs),
                int(kwargs["max_tokens"]),
                self.case,
            )
        except CapReached as exc:
            self.blocked = exc
            raise
        self.offered.append([tool["name"] for tool in kwargs.get("tools") or ()])
        return reservation

    def _refused(self, rid: str, exc: Exception) -> None:
        # An error status before any output is not billed; anything else stays booked.
        status = getattr(exc, "status_code", None)
        # Client errors are rejected before a billable response.  Server
        # errors are ambiguous: the provider may have accepted and charged
        # the request before returning 5xx, so keep the reservation booked.
        if isinstance(status, int) and 400 <= status < 500:
            self.ledger.settle(rid, None)
