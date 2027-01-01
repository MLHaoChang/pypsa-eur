"""Offline contracts for independent runs sharing the live spend ledger."""

import os

import pytest

from tools.live_spend import CapReached, Ledger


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
