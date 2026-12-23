"""The worst fault level for a filter is proven over the whole range (E6-02, E6-06)."""

import numpy as np
import pytest

from gridspine.static import fault_range as fr
from gridspine.static import harmonic_filter as hf

TERMS = ("share", "voltage", "filter_share", "admittance")
VN = 20.0


def _rss(v):
    """A TDD or a THD: the root sum square over the orders."""
    return np.sqrt((v**2).sum(axis=0))


def _terms(rng, hs):
    branches = [
        hf.single_tuned(
            "b", VN, rng.uniform(1, 15), h * 0.94, rng.uniform(15, 60), 50.0
        )
        for h in rng.choice([5, 7, 11], size=rng.integers(1, 3), replace=False)
    ]
    z_tr = (
        (rng.uniform(0, 0.02), rng.uniform(0, 0.6))
        if rng.random() < 0.5
        else (0.0, 0.0)
    )
    z = z_tr[0] * np.sqrt(hs) + 1j * hs * z_tr[1]
    return fr.Terms(hf.set_z(branches, hs), z, hs, VN)


def test_the_terms_are_the_engines_divider():
    hs = np.array([5.0, 7.0, 11.0])
    branches = (hf.single_tuned("b", VN, 7.05, 4.7, 40.0, 50.0),)
    t = fr.Terms(hf.set_z(branches, hs), 0.0, hs, VN)
    for s in (500.0, 700.0, 900.0):
        z_s = hf.grid_impedance(hs, VN, s)
        to_grid, to_set = hf._divide_set(branches, z_s, hs)
        assert t.share(1 / s)[:, 0] == pytest.approx(to_grid)
        assert t.filter_share(1 / s)[:, 0] == pytest.approx(to_set)
        # U_h in %: the grid's current through h U^2 / S
        assert t.voltage(1 / s)[:, 0] == pytest.approx(100 * hs * to_grid / s)
        assert t.admittance(1 / s)[:, 0] == pytest.approx(
            1 / abs(hf.set_z(branches, hs) + z_s)
        )


@pytest.mark.parametrize("term", TERMS)
def test_the_largest_value_on_an_interval_is_exact(term):
    rng = np.random.default_rng(602)
    hs = np.array([3.0, 4.9, 5.0, 7.0, 11.0, 13.0])
    inside = 0
    for _ in range(60):
        t = _terms(rng, hs)
        s = np.sort(rng.uniform(50, 3000, 2))
        lo, hi = 1 / s[1], 1 / s[0]
        x = np.linspace(lo, hi, 20001)
        swept = getattr(t, term)(x)
        largest = t.largest(term, lo, hi)[:, 0]
        assert (largest >= swept.max(axis=1) * (1 - 1e-12)).all()
        assert largest == pytest.approx(swept.max(axis=1), rel=1e-4)
        inside += int(
            (swept.max(axis=1) > np.maximum(swept[:, 0], swept[:, -1]) * 1.001).sum()
        )
    assert inside > 5  # some of the peaks do lie strictly inside the range


def test_no_level_of_a_sweep_is_worse_than_the_proven_one():
    """2,000 levels per case, fixed seed: never above the value by more than the stated share."""
    rng = np.random.default_rng(606)
    hs = np.array([5.0, 7.0, 11.0, 13.0, 17.0, 19.0])
    between = 0
    for _ in range(80):
        t = _terms(rng, hs)
        scale = rng.uniform(0.1, 20, len(hs)) / hs
        s = np.sort(rng.uniform(50, 3000, 2))
        name = str(rng.choice(["share", "voltage"]))
        w = fr.worst(_rss, [(t, name, scale)], *s)
        swept = _rss(scale[:, None] * getattr(t, name)(1 / np.linspace(*s, 2000)))
        assert swept.max() <= w.upper * (1 + 1e-12) and swept.max() <= w.value * (
            1 + fr.RTOL
        )
        assert w.value <= w.upper <= w.value * (1 + fr.RTOL) * (1 + 1e-12)
        assert s[0] * (1 - 1e-12) <= w.sk_mva <= s[1] * (1 + 1e-12)
        at = _rss(scale[:, None] * getattr(t, name)(1 / w.sk_mva))[0]
        assert at == pytest.approx(w.value, rel=1e-9)
        between += s[0] * 1.001 < w.sk_mva < s[1] * 0.999
    assert between > 5


def test_the_verdict_is_decided_on_both_sides_of_a_close_limit():
    rng = np.random.default_rng(7)
    hs = np.array([5.0, 7.0, 11.0])
    t, scale = _terms(rng, hs), np.array([20.0, 9.0, 4.5])
    args = (_rss, [(t, "share", scale)], 300.0, 900.0)
    top = _rss(scale[:, None] * t.share(1 / np.linspace(300, 900, 200001))).max()
    for factor, verdict in ((1 - 1e-5, "fail"), (1 + 1e-5, "pass")):
        assert fr.worst(*args, limit=top * factor).verdict(top * factor) == verdict


def test_a_range_that_cannot_be_decided_reads_unknown():
    w = fr.Worst(value=4.99, sk_mva=500.0, upper=5.01)
    assert (
        w.verdict(5.0) == "unknown"
        and w.verdict(4.9) == "fail"
        and w.verdict(5.02) == "pass"
    )


@pytest.mark.parametrize("pair", [(0.0, 5.0), (500.0, 400.0), (-1.0, 5.0)])
def test_a_range_without_two_levels_in_order_is_refused(pair):
    t = _terms(np.random.default_rng(1), np.array([5.0]))
    with pytest.raises(ValueError, match="min <= max"):
        fr.worst(_rss, [(t, "share", [1.0])], *pair)


def test_one_level_is_its_own_worst():
    t = _terms(np.random.default_rng(1), np.array([5.0]))
    w = fr.worst(_rss, [(t, "share", [1.0])], 500.0, 500.0)
    assert (
        w.value == w.upper == pytest.approx(t.share(1 / 500.0)[0, 0])
        and w.sk_mva == 500.0
    )


@pytest.mark.parametrize("cut", ["MAX_INTERVALS", "MAX_ROUNDS"])
def test_a_search_that_gives_up_still_bounds_every_level(monkeypatch, cut):
    # stopped at once, the bound must cover what was not looked at, and a limit under it stays open
    rng = np.random.default_rng(606)
    hs = np.array([5.0, 7.0, 11.0])
    cases = [_terms(rng, hs) for _ in range(40)]
    s = np.linspace(100, 3000, 4001)
    monkeypatch.setattr(fr, cut, 1)
    left_open = 0
    for t in cases:
        swept = _rss(t.voltage(1 / s)).max()
        w = fr.worst(_rss, [(t, "voltage", np.ones(3))], 100, 3000)
        assert w.upper >= swept * (1 - 1e-9)
        if w.value < swept * (
            1 - 1e-6
        ):  # the peak was not found: no pass just under it
            assert w.verdict(0.5 * (w.value + swept)) == "unknown"
            left_open += 1
    assert left_open


def test_a_limit_just_above_the_worst_level_is_decided_and_not_given_up():
    # a coarse ``rtol`` would stop at a bound above the limit: the halving goes on for the limit alone
    rng = np.random.default_rng(606)
    hs = np.array([5.0, 7.0, 11.0])
    s = np.linspace(100, 3000, 20001)
    inside = 0
    for _ in range(40):
        t = _terms(rng, hs)
        swept = _rss(t.voltage(1 / s))
        inside += 0 < swept.argmax() < len(s) - 1
        args = (_rss, [(t, "voltage", np.ones(3))], 100, 3000)
        for factor, verdict in ((1 - 1e-3, "fail"), (1 + 1e-3, "pass")):
            limit = swept.max() * factor
            assert fr.worst(*args, limit=limit, rtol=0.05).verdict(limit) == verdict
    assert inside
