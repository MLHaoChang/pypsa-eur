"""Each run gets a bounded, thread-local allocation of helper workers."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from services.adequacy import product_workers
from services.adequacy.mc import BatchStopped
from services.solver import process_uc


@pytest.fixture
def share():
    from services import helper_share

    return helper_share


@pytest.mark.parametrize(
    "cores,runs,most,expected",
    [
        (4, 1, 8, (3,)),
        (4, 2, 8, (2, 1)),
        (4, 3, 8, (1, 1, 1)),
        (8, 3, 8, (3, 2, 2)),
        (8, 3, 2, (2, 2, 2)),
        (2, 1, 8, (1,)),
        (1, 1, 8, (1,)),
        (None, 1, 8, (1,)),
    ],
)
def test_split(share, cores, runs, most, expected):
    assert share.split(cores, runs, most) == expected


def test_split_preserves_budget_and_spreads_remainder_first(share):
    for cores in range(1, 65):
        budget = max(1, cores - 1)
        for runs in range(1, budget + 1):
            for most in (1, 3, 64):
                counts = share.split(cores, runs, most)
                assert len(counts) == runs
                assert sum(counts) == min(budget, runs * most)
                assert 1 <= counts[-1] <= counts[0] <= most
                assert counts[0] - counts[-1] <= 1
                assert tuple(sorted(counts, reverse=True)) == counts


@pytest.mark.parametrize("cores,runs", [(4, 4), (1, 2), (None, 2)])
def test_split_refuses_more_runs_than_available(share, cores, runs):
    with pytest.raises(ValueError, match="too many runs"):
        share.split(cores, runs, 8)


@pytest.mark.parametrize("inputs", [(0, 1, 8), (4, 0, 8), (4, 1, 0)])
def test_split_refuses_invalid_inputs(share, inputs):
    with pytest.raises(ValueError):
        share.split(*inputs)


@pytest.mark.parametrize("value", [0, -1, True, 1.0, 1.5, "2", None])
def test_given_requires_a_positive_integer(share, value):
    with pytest.raises(ValueError, match="positive integer"):
        with share.given(value):
            pytest.fail("invalid helper allocation was applied")


def test_nested_shares_can_only_reduce_the_limit(share):
    assert share.allowed(8) == 8
    with share.given(4):
        assert share.allowed(3) == 3
        assert share.allowed(8) == 4
        with share.given(6):
            assert share.allowed(8) == 4
        with share.given(2):
            assert share.allowed(8) == 2
        assert share.allowed(8) == 4
    assert share.allowed(8) == 8


@pytest.mark.parametrize("error", [RuntimeError, BatchStopped])
def test_previous_share_returns_after_error_or_stop(share, error):
    with share.given(4):
        with pytest.raises(error), share.given(2):
            assert share.allowed(8) == 2
            raise error()
        assert share.allowed(8) == 4
    assert share.allowed(8) == 8


def test_concurrent_threads_keep_their_own_limit(share):
    both_ready = Barrier(2, timeout=5)

    def share_in_thread(number):
        with share.given(number):
            both_ready.wait()
            result = share.allowed(8)
            both_ready.wait()
            return result

    with ThreadPoolExecutor(max_workers=2) as threads:
        assert list(threads.map(share_in_thread, (2, 3))) == [2, 3]
    assert share.allowed(8) == 8


@pytest.mark.parametrize("cores,expected", [(1, 1), (2, 1), (4, 3), (8, 7), (None, 1)])
def test_existing_worker_defaults(monkeypatch, cores, expected):
    monkeypatch.setattr(process_uc.os, "cpu_count", lambda: cores)
    assert process_uc.check_workers() == product_workers.cores() == expected


def test_default_worker_counts_obey_given_limit(share, monkeypatch):
    monkeypatch.setattr(process_uc.os, "cpu_count", lambda: 8)
    with share.given(2):
        assert process_uc.check_workers() == product_workers.cores() == 2
        assert product_workers.Crew().workers == 2
        assert product_workers.Crew(workers=3).workers == 3
