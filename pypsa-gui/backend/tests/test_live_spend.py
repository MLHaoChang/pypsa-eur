"""The live-run dollar cap (tools/live_spend.py) stops a run without a paid call."""

import multiprocessing
from types import SimpleNamespace

import pytest

from tools import live_spend
from tools.live_spend import CapReached, Ledger, MeteredClient, actual_cost, worst_cost


def _initialized_ledger(share, tmp_path):
    path = tmp_path / "spend.json"
    Ledger.initialize(share, path, team="offline-A")
    return Ledger(share, path, team="offline-A", share_usd=share)


class _Usage(SimpleNamespace):
    def model_dump(self, exclude_none=True):
        return dict(self.__dict__)


class _FakeSDK:
    """Counts what would have been paid calls; never touches the network."""

    def __init__(self, usage, stop_reason="end_turn"):
        self.sent, self.usage, self.stop_reason = 0, usage, stop_reason
        self.messages = self

    def create(self, **kwargs):
        self.sent += 1
        return SimpleNamespace(usage=_Usage(**self.usage))

    def stream(self, **kwargs):
        self.sent += 1
        fake = self

        class _Manager:
            def __enter__(self):
                return SimpleNamespace(
                    current_message_snapshot=SimpleNamespace(
                        usage=_Usage(**fake.usage), stop_reason=fake.stop_reason
                    )
                )

            def __exit__(self, *exc):
                return False

        return _Manager()


USAGE = {
    "input_tokens": 1000,
    "cache_creation_input_tokens": 60000,
    "cache_read_input_tokens": 60000,
    "output_tokens": 800,
}
REQUEST = {"model": "claude-sonnet-5", "max_tokens": 4096, "messages": []}


def test_prices_cover_all_four_token_kinds():
    # 1000*2 + 60000*2.5 + 60000*0.2 + 800*10 USD per million
    assert (
        actual_cost("claude-sonnet-5", USAGE)
        == 2_000_000 + 150_000_000 + 12_000_000 + 8_000_000
    )
    one_hour = {**USAGE, "cache_creation": {"ephemeral_1h_input_tokens": 60000}}
    assert (
        actual_cost("claude-sonnet-5", one_hour)
        == 2_000_000 + 240_000_000 + 12_000_000 + 8_000_000
    )
    # The reservation is never below what the same request can cost.
    assert worst_cost("claude-sonnet-5", 121000, 800) >= actual_cost(
        "claude-sonnet-5", one_hour
    )


def test_unknown_model_and_price_changing_fields_are_refused(tmp_path):
    ledger = _initialized_ledger(1.0, tmp_path)
    sdk = _FakeSDK(USAGE)
    client = MeteredClient(sdk, ledger, count=lambda kw: 10)
    with pytest.raises(CapReached):
        client.messages.create(**{**REQUEST, "model": "claude-next"})
    with pytest.raises(CapReached):
        client.messages.create(**REQUEST, speed="fast")
    assert sdk.sent == 0


def test_anthropic_5xx_keeps_reservation_conservative(tmp_path):
    class HTTPFailure(RuntimeError):
        status_code = 503

    class Failing(_FakeSDK):
        def create(self, **kwargs):
            self.sent += 1
            raise HTTPFailure("server error")

    ledger = _initialized_ledger(1.0, tmp_path)
    client = MeteredClient(Failing(USAGE), ledger, count=lambda kw: 1000)
    with pytest.raises(HTTPFailure):
        client.messages.create(**REQUEST)
    assert ledger.summary()["unsettled"] == 1


def test_cap_stops_the_run_before_send(tmp_path):
    ledger = _initialized_ledger(0.80, tmp_path)
    sdk = _FakeSDK(USAGE)
    client = MeteredClient(sdk, ledger, count=lambda kw: 121000)
    sent = 0
    with pytest.raises(CapReached):
        for _ in range(10):
            with client.messages.stream(**REQUEST):
                pass
            sent += 1
    # Each reserves 0.525 USD and settles at 0.172; a third reservation cannot fit.
    assert sent == sdk.sent == 2
    assert ledger.summary()["booked_usd"] == pytest.approx(0.344)
    assert ledger.summary()["booked_usd"] <= 0.80


def test_a_cut_stream_keeps_its_reservation(tmp_path):
    ledger = _initialized_ledger(5.0, tmp_path)
    client = MeteredClient(_FakeSDK({}), ledger, count=lambda kw: 1000)
    with client.messages.stream(**REQUEST):
        pass
    summary = ledger.summary()
    assert summary["unsettled"] == 1
    assert summary["booked_usd"] == pytest.approx(
        worst_cost("claude-sonnet-5", 1000, 4096) / 1e9
    )


def test_a_stream_cut_after_message_start_keeps_its_reservation(tmp_path):
    ledger = _initialized_ledger(5.0, tmp_path)
    sdk = _FakeSDK({**USAGE, "output_tokens": 1}, stop_reason=None)
    client = MeteredClient(sdk, ledger, count=lambda kw: 1000)
    with client.messages.stream(**REQUEST):
        pass
    summary = ledger.summary()
    assert summary["unsettled"] == 1
    assert summary["booked_usd"] == pytest.approx(
        worst_cost("claude-sonnet-5", 1000, 4096) / 1e9
    )


def _worker(path, results):
    client = MeteredClient(
        _FakeSDK(USAGE),
        Ledger(1.0, path, team="offline-A", share_usd=1.0),
        count=lambda kw: 121000,
    )
    sent = 0
    try:
        for _ in range(20):
            client.messages.create(**REQUEST)
            sent += 1
    except CapReached:
        pass
    results.put(sent)


def test_processes_share_one_cap(tmp_path):
    path = tmp_path / "spend.json"
    Ledger.initialize(1.0, path, team="offline-A")
    results = multiprocessing.Queue()
    workers = [
        multiprocessing.Process(target=_worker, args=(path, results)) for _ in range(4)
    ]
    for w in workers:
        w.start()
    for w in workers:
        w.join(30)
    sent = sum(results.get(timeout=5) for _ in workers)
    summary = Ledger(1.0, path, team="offline-A", share_usd=1.0).summary()
    assert summary["requests"] == sent and summary["unsettled"] == 0
    assert summary["booked_usd"] == pytest.approx(sent * 0.172)
    assert summary["booked_usd"] <= 1.0 and sent <= 5


def test_spend_file_must_be_outside_the_repository(monkeypatch):
    monkeypatch.setenv("ASSISTANT_LIVE_SPEND", str(live_spend.REPO / "spend.json"))
    with pytest.raises(ValueError):
        live_spend.spend_file()


@pytest.mark.parametrize("contents", [None, "", '{"requests": []}'])
def test_uninitialized_ledger_refuses_without_opening_a_share(tmp_path, contents):
    path = tmp_path / "spend.json"
    if contents is not None:
        path.write_text(contents)
    with pytest.raises(CapReached, match="initialized spend file"):
        Ledger(1.0, path, team="offline-A", share_usd=1.0).reserve(
            "claude-sonnet-5", 10, 10, "missing"
        )
    if contents is None:
        assert not path.exists()
    else:
        assert path.read_text() == contents


def test_initialized_ledger_binds_team_share_and_keeps_existing_bookings(tmp_path):
    import json

    path = tmp_path / "spend.json"
    Ledger.initialize(1.10, path, team="offline-A")
    assert json.loads(path.read_text()) == {
        "team": "offline-A",
        "share_nano": 1_100_000_000,
        "initialized_at": json.loads(path.read_text())["initialized_at"],
        "requests": [],
    }
    assert json.loads(path.read_text())["initialized_at"].endswith("Z")
    ledger = Ledger(1.0, path, team="offline-A", share_usd=1.10)
    ledger.reserve("claude-sonnet-5", 10, 10, "booked")
    before = path.read_bytes()
    with pytest.raises(CapReached, match="already exists"):
        Ledger.initialize(1.10, path, team="offline-A")
    for team, share in [("offline-B", 1.10), ("offline-A", 1.0)]:
        with pytest.raises(CapReached, match="team or share"):
            Ledger(1.0, path, team=team, share_usd=share).summary()
    assert path.read_bytes() == before
    assert ledger.summary()["cap_usd"] == 1.0


def test_home_change_requires_the_existing_team_ledger(monkeypatch, tmp_path):
    monkeypatch.delenv("ASSISTANT_LIVE_SPEND", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "first"))
    Ledger.initialize(1.0, team="offline-A")
    old = Ledger(1.0, team="offline-A", share_usd=1.0)
    old.reserve("claude-sonnet-5", 10, 10, "booked")
    monkeypatch.setenv("HOME", str(tmp_path / "second"))
    new = Ledger(1.0, team="offline-A", share_usd=1.0)
    with pytest.raises(CapReached, match="restore the team's existing file"):
        new.validate()
    assert not new.path.exists()
    new.path.parent.mkdir(parents=True)
    new.path.write_bytes(old.path.read_bytes())
    assert new.summary() == old.summary()


@pytest.mark.parametrize("amount", [-1, 1.5, "10", True, None])
def test_corrupt_booked_amount_refuses_without_changing_ledger(tmp_path, amount):
    import json

    ledger = _initialized_ledger(1.0, tmp_path)
    rid = ledger.reserve("claude-sonnet-5", 10, 10, "booked")
    ledger.settle(rid, {"input_tokens": 10, "output_tokens": 10})
    state = json.loads(ledger.path.read_text())
    state["requests"][0]["nano"] = amount
    ledger.path.write_text(json.dumps(state))
    before = ledger.path.read_bytes()
    with pytest.raises(CapReached, match="invalid booked amount"):
        ledger.reserve("claude-sonnet-5", 10, 10, "second")
    assert ledger.path.read_bytes() == before


def test_negative_calculated_settlement_keeps_the_reservation(tmp_path):
    ledger = _initialized_ledger(1.0, tmp_path)
    rid = ledger.reserve("claude-sonnet-5", 10, 10, "booked")
    before = ledger.path.read_bytes()
    with pytest.raises(CapReached, match="negative cost"):
        ledger.settle(rid, {"input_tokens": -100})
    assert ledger.path.read_bytes() == before
    assert ledger.summary()["own_unsettled"] == 1
