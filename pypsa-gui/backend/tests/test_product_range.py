# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The unfavourable end of a delivered share (``product_range``): how often it holds, and the worst state behind it."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from tests.test_product_system import CONTRACT, YEAR, _hub, _network

from services.adequacy import product_dispatch as P
from services.adequacy import product_range as G
from services.adequacy.product_range import chains_of
from services.adequacy.product_system import ProductTerms, read_system

W = 0.025


def _held(years: np.ndarray, truth: float) -> float:
    """Share of the rows of ``years`` whose unfavourable end includes the true mean."""
    return np.mean(
        [G.unfavourable_end(row, W, *G.ERRORS[:2]) >= truth for row in years]
    )


@pytest.mark.parametrize(
    "often, large, years",
    [(0.5, 1 / 1000, 400), (0.5, 1 / 300, 100), (1.0, 1 / 2000, 2000)],
)
def test_a_small_loss_does_not_hide_a_large_rare_one(often, large, years):
    """GK A2's cases: 0.02 % in many years, 1.5 % in one of very many."""
    rng, shape = np.random.default_rng(3), (500, years)
    small = (rng.random(shape) < often) * rng.exponential(0.0002, shape)
    big = (rng.random(shape) < large) * rng.exponential(0.015, shape)
    truth = often * 0.0002 + large * 0.015
    assert _held(small + big, truth) >= 0.975


@pytest.mark.parametrize("years", [20, 100, 400])
def test_two_machines_that_must_be_out_together(years):
    """A loss in one year of 28, 0.3 % on average: the usual range alone holds in 40 to 90 % of the cases."""
    rng, shape = np.random.default_rng(5), (500, years)
    lost = (rng.random(shape) < 1 / 28) * rng.exponential(0.003, shape)
    assert _held(lost, 0.003 / 28) >= 0.975


def test_frequent_losses_keep_a_narrow_range():
    """0.7 % missed on average, every year: the end stays within half of it, and holds."""
    years = np.random.default_rng(4).gamma(1.2, 0.007 / 1.2, (500, 400))
    assert _held(years, 0.007) >= 0.975
    ends = [G.unfavourable_end(row, W, *G.ERRORS[:2]) for row in years]
    assert np.median(ends) < 1.5 * 0.007


@pytest.mark.parametrize("large, years", [(1 / 50, 400), (1 / 3, 100), (1 / 2000, 400)])
def test_nothing_or_w_scatters_most_and_holds_too(large, years):
    lost = (np.random.default_rng(6).random((500, years)) < large) * W
    assert _held(lost, large * W) >= 0.975


def test_the_end_by_hand():
    from scipy.stats import beta

    def end(values):
        return G.unfavourable_end(values, W, 0.0125, 0.00625) / W

    none, nothing_above = np.zeros(400), 1 - 0.00625 ** (1 / 400)
    assert end(none) == pytest.approx(1 - 0.0125 ** (1 / 400) + nothing_above)
    # 28 years of a tenth of W and two above it: 4.8, so 5 marks, at half the error.
    some = none.copy()
    some[:30], some[:2] = 0.1 * W, 0.3
    above = beta.ppf(1 - 0.00625, 3, 398)
    assert end(some) == pytest.approx(beta.ppf(1 - 0.00625, 6, 395) + above)
    # Any loss at all counts as one mark, and three whole ones as three.
    some[:30] = 0.0
    some[0] = 1e-6 * W
    one = beta.ppf(1 - 0.00625, 2, 399)
    assert end(some) == pytest.approx(one + nothing_above)
    some[:30] = 0.1 * W
    assert end(some) == pytest.approx(beta.ppf(1 - 0.00625, 4, 397) + nothing_above)
    assert end(np.ones(3)) == 2.0
    assert G.unfavourable_end(none + 0.1, 0.0, 0.0125, 0.00625) == pytest.approx(0.1)
    assert G.highest_chance(3, 3, 0.01) == 1.0
    assert sum(G.ERRORS) == pytest.approx(0.025)


def _small_and_large(rng, shape) -> np.ndarray:
    """0.02 % in every other year, 1.5 % in one of 300. Its mean is 0.015 %."""
    small = (rng.random(shape) < 0.5) * rng.exponential(0.0002, shape)
    return small + (rng.random(shape) < 1 / 300) * rng.exponential(0.015, shape)


@pytest.mark.parametrize(
    "draw, truth",
    [
        (_small_and_large, 0.5 * 0.0002 + 0.015 / 300),
        (lambda rng, shape: (rng.random(shape) < 1 / 28) * W, W / 28),
        (lambda rng, shape: rng.gamma(1.2, 0.007 / 1.2, shape), 0.007),
        (lambda rng, shape: (rng.random(shape) < 0.9) * 0.02, 0.018),
    ],
)
def test_all_looks_together_decide_wrongly_in_at_most_one_case_of_twenty(draw, truth):
    """The true share lies exactly at the goal, so every decision is a false one (GK A2). Six looks, and the drawing
    stops at the first of them that decides."""
    looks = [50 * 2**k for k in range(6)]
    years = draw(np.random.default_rng(11), (400, looks[-1]))
    false = {"reached": 0, "missed": 0}
    for row in years:
        for n in looks:
            low, high = G.share_range(row[:n], W, 0.0, looks=len(looks))
            if high < truth or low > truth:
                false["reached" if high < truth else "missed"] += 1
                break
    assert max(false.values()) <= 0.025 * len(years)


def test_the_range_by_hand():
    from scipy.stats import beta, norm

    # 40 years of a tenth of W and 10 of twice W: S = 14, no rounding.
    missed = np.r_[np.full(40, 0.1 * W), np.full(10, 2 * W), np.zeros(350)]
    usual = norm.ppf(1 - 0.0125) * missed.std(ddof=1) / 20
    low, high = G.share_range(missed, W, 0.001, looks=2)
    exact = W * beta.ppf(0.00625, 14, 387)
    assert low == pytest.approx(min(missed.mean() - usual, exact))
    assert exact == pytest.approx(G.favourable_end(missed, W, 0.0125))
    top = W * (beta.ppf(1 - 0.003125, 15, 386) + beta.ppf(1 - 0.003125, 11, 390))
    assert high == pytest.approx(max(missed.mean() + usual, top) + 0.001)
    one_look = G.share_range(missed, W, 0.0)
    assert low < one_look[0] and high - 0.001 > one_look[1]
    # Where each end is the usual one: a W far above every loss, and a far smaller one.
    even = np.linspace(0.4, 0.6, 400)
    half = norm.ppf(0.975) * even.std(ddof=1) / 20
    assert G.share_range(even, 0.1, 0.0)[1] == pytest.approx(0.5 + half)
    assert G.share_range(np.zeros(400), W, 0.0)[0] == 0.0


def test_the_lower_end_by_hand():
    from scipy.stats import beta

    lost = np.zeros(400)
    lost[:19] = 0.1 * W  # 1.9 marks count as one
    assert G.favourable_end(lost, W, 0.05) / W == pytest.approx(beta.ppf(0.025, 1, 400))
    lost[19] = 0.1 * W  # ten parts make a whole one
    assert G.favourable_end(lost, W, 0.05) / W == pytest.approx(beta.ppf(0.025, 2, 399))
    assert G.favourable_end(lost[:5], W, 0.05) == 0.0
    assert G.favourable_end(lost, 0.0, 0.05) == 0.0
    assert G.lowest_chance(3, 3, 0.05) == pytest.approx(0.05 ** (1 / 3))


def test_the_end_of_the_worst_state_by_hand():
    from scipy.stats import chi2, t

    # Half of the error for each of two states; the lengths of repairs alone give the higher end here.
    shares = np.array([[0.01, 0.03, 0.02], [0.0, 0.0, 0.0]])
    repairs = 0.02 * 6 / chi2.ppf(0.05, 6)
    assert repairs > 0.02 + t.ppf(0.95, 2) * 0.01 / 3**0.5
    assert G.worst_end(shares, 0.1) == pytest.approx(repairs)
    assert G.worst_end(shares, 0.1, owed=0.08) == pytest.approx(0.08 + repairs)
    # A few very long ones among many: the usual range is the higher one.
    mixed = np.array([[0.0] * 19 + [0.4]])
    usual = 0.02 + t.ppf(0.95, 19) * mixed.std(ddof=1) / 20**0.5
    assert G.worst_end(mixed, 0.05) == pytest.approx(usual)
    assert G.worst_end(shares * 40, 0.1) == 1.0


def test_the_end_of_the_worst_state_holds_for_long_repairs():
    rng = np.random.default_rng(2)
    ends = [G.worst_end(rng.exponential(0.05, (1, 20)), 0.025) for _ in range(4000)]
    assert np.mean(np.array(ends) < 0.05) == pytest.approx(0.025, abs=0.008)


# ── whose failure helps ───────────────────────────────────────────────────


def _acts(n, product: str) -> dict:
    system = read_system(n)
    acts = G.effects(system, system.products[product][0])
    return {m.removeprefix("link:"): x for m, x in acts.items()}


def test_whose_failure_helps_a_product():
    n = _hub()
    n.add("Bus", ["grid", "nh3", "b"], carrier=["AC", "NH3", "H2"])
    n.add("Link", "import", bus0="grid", bus1="hub", p_nom=50.0)
    n.add("Link", "fuel cell", bus0="h2", bus1="hub", p_nom=5.0, efficiency=0.5)
    n.add("Link", "synthesis", bus0="h2", bus1="nh3", p_nom=5.0, efficiency=0.8)
    n.add("Link", "make b", bus0="hub", bus1="b", p_nom=5.0, efficiency=0.5)
    n.add("Load", ["works", "nh3", "b"], bus=["hub", "nh3", "b"], p_set=2.0)
    hurts, helps = (True, False), (False, True)
    acts = _acts(n, "h2")
    assert acts["supply"] == acts["electrolyser"] == acts["store:tank"] == hurts
    assert acts["import"] == hurts  # the only way for what it takes
    assert acts["fuel cell"] == (True, True)
    assert acts["synthesis"] == acts["make b"] == helps
    # The synthesis takes hydrogen, whose power could have made b.
    assert _acts(n, "b")["synthesis"] == helps
    assert _acts(n, "nh3")["synthesis"] == hurts


def test_a_link_that_runs_both_ways_acts_both_ways():
    n = _hub()
    n.add("Bus", "far", carrier="AC")
    n.add("Load", "village", bus="far", p_set=2.0)
    n.add("Link", "cable", bus0="hub", bus1="far", p_nom=5.0, p_min_pu=-1.0)
    assert _acts(n, "h2")["cable"] == (True, True)


def test_one_connection_counts_with_all_its_links():
    """Two links of one cable: one brings what the product needs, the other serves another load."""
    n = _hub()
    n.add("Bus", ["far", "farther"], carrier="AC")
    n.add("Load", "village", bus="farther", p_set=2.0)
    n.add("Link", ["feeder", "idle"], bus0="hub", bus1=["farther", "far"], p_nom=5.0)
    n.links["physical_connection"] = "cable"
    # Without the cable the product has no way left that the village's power could take.
    assert _acts(n, "h2")["electrolyser"] == (True, False)
    n.add("Link", "spare", bus0="hub", bus1="h2", p_nom=5.0, efficiency=0.68)
    assert _acts(n, "h2")["electrolyser"] == (True, True)


# ── the worst state ───────────────────────────────────────────────────────


def _worst(n, starts=2, runs=3, terms=(), groups=(), **kw):
    system = read_system(n, terms=terms)
    chains = chains_of(system.machines, groups)
    seed = np.random.SeedSequence(1)
    return G.worst_years(
        system,
        chains,
        G.here(P.Dispatch(system)),
        seed=seed,
        starts=starts,
        runs=runs,
        **kw,
    )


def _failing(store: float = 0.0, q: float = 0.01, mttr: float = 48.0):
    return _hub(store, outage_rate_value=q, outage_rate_basis="FOR", mttr_hours=mttr)


def test_a_year_from_the_worst_state_begins_with_an_outage():
    """No store: 48 h of repair and 1 % of the rest of the year."""
    values, _owed = _worst(_failing(), starts=1, runs=60)["h2"]["in_time"]
    assert values.shape == (1, 60)
    assert values.mean() == pytest.approx(0.01 + 0.99 * 48 / YEAR, rel=0.12)
    assert values.min() > 0.0


def test_the_worst_state_has_empty_stores():
    """With the machine running at once, only an empty store can leave the first hours short."""
    n = _hub(200.0, outage_rate_value=1e-9, outage_rate_basis="FOR", mttr_hours=1.0)
    missed = _worst(n, starts=1, runs=4)["h2"]["in_time"][0] * CONTRACT * YEAR
    # One hour of repair on average, with nothing in the store.
    assert missed.min() >= CONTRACT - 1e-3


def test_what_is_still_owed_counts_as_lost():
    found = _worst(_failing(), starts=1, runs=2)["h2"]
    for_good, owed = found["with_make_up"]
    assert owed == pytest.approx(720 / YEAR)
    assert np.all(for_good < found["in_time"][0]) and found["in_time"][1] == 0.0
    terms = [ProductTerms("h2", make_up_hours=0)]
    both = _worst(_failing(), starts=1, runs=2, terms=terms)["h2"]
    assert both["with_make_up"][1] == 0.0
    np.testing.assert_array_equal(both["with_make_up"][0], both["in_time"][0])


def _two_halves(n) -> None:
    """A contract of 10 an hour in the first half of the year and of 25 in the second."""
    n.set_snapshots(pd.date_range("2030-01-01", periods=48, freq="h"))
    n.loads_t.p_set["offtake"] = pd.Series(np.repeat([10.0, CONTRACT], 24), n.snapshots)
    n.snapshot_weightings["generators"] = np.repeat([182.55, 182.45], 24)


def test_the_most_a_contract_can_owe():
    """A contract of 10 and 25 an hour in turn, half a year each: the 720 h with the most count."""
    n = _failing()
    _two_halves(n)
    total = YEAR / 2 * (10.0 + CONTRACT)
    owed = _worst(n, starts=1, runs=2)["h2"]["with_make_up"][1]
    assert owed == pytest.approx(720 * CONTRACT / total, rel=1e-2)


def test_every_start_has_its_own_hours():
    """The same repairs from the first and from the second half of the year, with 10 and 25 an hour to deliver."""
    n = _failing(q=1e-9)
    _two_halves(n)
    first, second = _worst(n, starts=2, runs=2)["h2"]["in_time"][0]
    # The second start is the last hour of the first half, so one hour counts 10 instead of 25.
    one_hour = 15.0 / (YEAR / 2 * (10.0 + CONTRACT))
    np.testing.assert_allclose(second + one_hour, first * CONTRACT / 10.0, rtol=1e-3)


def test_a_machine_that_works_both_ways_is_tried_both_ways():
    n = _failing()
    n.add("Load", "works", bus="hub", p_set=2.0)
    assert _worst(n)["h2"]["in_time"][0].shape == (2, 3)
    data = {"outage_rate_value": 0.01, "outage_rate_basis": "FOR", "mttr_hours": 9.0}
    n.add("Link", "cell 0", bus0="h2", bus1="hub", p_nom=5.0, efficiency=0.5, **data)
    assert _worst(n, starts=2, runs=2)["h2"]["in_time"][0].shape == (4, 2)
    for k in range(1, 4):
        n.add(
            "Link",
            f"cell {k}",
            bus0="h2",
            bus1="hub",
            p_nom=5.0,
            efficiency=0.5,
            **data,
        )
    assert np.all(_worst(n)["h2"]["in_time"][0] == 1.0)


def _random_system(rng, make_up=0):
    """Power, one or two electrolysers, and by chance a second product, one made of the first, a fuel cell, stores."""
    n = _network(48)
    n.add("Bus", ["hub", "h2"], carrier=["AC", "H2"])
    sun = np.clip(
        np.sin(np.arange(48) / rng.uniform(3, 9)) + rng.normal(0, 0.1, 48), 0, 1
    )
    n.add("Generator", "sun", bus="hub", p_nom=rng.uniform(0, 120))
    n.generators_t.p_max_pu["sun"] = pd.Series(sun, n.snapshots)
    n.add("Generator", "grid", bus="hub", p_nom=rng.uniform(40, 110))
    for k in range(rng.integers(1, 3)):
        size = rng.uniform(15, 60)
        n.add("Link", f"e{k}", bus0="hub", bus1="h2", p_nom=size, efficiency=0.68)
    n.add("Load", "h2", bus="h2", p_set=rng.uniform(5, 25))
    if rng.random() < 0.7:
        n.add("Load", "works", bus="hub", p_set=rng.uniform(5, 40))
    if rng.random() < 0.6:
        size = rng.uniform(5, 20)
        n.add("Link", "cell", bus0="h2", bus1="hub", p_nom=size, efficiency=0.5)
    for bus, source, share in (("nh3", "h2", 0.5), ("b", "hub", 0.5)):
        if rng.random() < share:
            n.add("Bus", bus, carrier="NH3")
            size = rng.uniform(5, 30)
            n.add("Link", bus, bus0=source, bus1=bus, p_nom=size, efficiency=0.8)
            n.add("Load", bus, bus=bus, p_set=rng.uniform(2, 8))
    if rng.random() < 0.8:
        n.add("Store", "tank", bus="h2", e_nom=rng.uniform(20, 800))
    loads = list(n.loads.bus)
    rng.shuffle(loads)
    order = loads if rng.random() < 0.5 else ()
    products = [b for b in loads if b != "hub"] if make_up else ()
    terms = [ProductTerms(p, make_up_hours=make_up) for p in products]
    return read_system(n, priority=order, terms=terms)


@pytest.mark.parametrize("seed", range(4))
def test_no_state_misses_more_than_the_worst_one(seed):
    """GK A2's condition 4: 50 random states each, with the same outages afterwards: machines, stores, and what is
    still open of every contract. Neither the share in time nor what is lost for good is larger."""
    rng, hours, wait = np.random.default_rng(seed), 216, 48
    for _system in range(10):
        system = _random_system(rng, wait)
        dispatch, names = P.Dispatch(system), [m.name for m in system.machines]
        h = np.resize(np.roll(system.year, -int(rng.integers(48))), hours + wait)
        chain = SimpleNamespace(q=0.08, mttr_hours=20.0, name="any")
        later = {m: G._path(rng, chain, h.size, False) for m in names}
        first = {m: np.arange(h.size) < rng.geometric(1 / 20) for m in names}
        most = {
            p: np.full(wait, system.demand[b][0])
            for p, (b, _t) in system.products.items()
        }

        def missed(running, full, owed):
            """Per product: short, lost for good, and what of the amounts open before never came in."""
            down = {m: later[m] | (first[m] & (m not in running)) for m in names}
            x = dispatch.run(down, h, full=full, owed=owed)
            return {
                p: (
                    x.short[p][:hours].sum(),
                    (x.short[p] - x.made_up[p])[:hours].sum(),
                    owed[p].sum() - (x.late[p] - x.made_up[p]).sum(),
                )
                for p in system.products
            }

        chains = [G.Chain("machine", SimpleNamespace(name=m), (m,)) for m in names]
        worst = {
            p: [missed(s, 0.0, most)[p] for s in G._states(system, bus, chains)]
            for p, (bus, _t) in system.products.items()
        }
        for _state in range(5):
            running = {m for m in names if rng.random() < 0.5}
            owed = {p: x * (rng.random(wait) < rng.random()) for p, x in most.items()}
            found = missed(running, float(rng.random()), owed)
            for p, (short, lost, never) in found.items():
                assert short <= max(x[0] for x in worst[p]) + 1e-2
                assert (
                    lost + never <= most[p].sum() + max(x[1] for x in worst[p]) + 1e-2
                )


def test_the_range_covers_the_one_state_that_lost_more_for_good():
    """Of 400 random states one loses 1.6 % more for good than the worst state (h2, the lowest rank). The make-up
    period that the worst state owes in the range is many times that."""
    n = _network(24)
    n.add("Bus", ["hub", "h2", "x"], carrier=["AC", "H2", "NH3"])
    n.add("Generator", ["wind", "grid"], bus="hub", p_nom=[2.55, 63.08])
    n.add("Link", ["e0", "e1"], bus0="hub", bus1="h2", p_nom=[24.64, 30.08])
    n.links["efficiency"] = 0.68
    n.add("Link", "syn", bus0="h2", bus1="x", bus2="hub", p_nom=13.75, efficiency=0.8)
    n.links["efficiency2"] = [np.nan, np.nan, -0.1]
    n.links["bus2"] = ["", "", "hub"]
    n.add(
        "Load", ["h2", "works", "x"], bus=["h2", "hub", "x"], p_set=[21.9, 13.96, 5.5]
    )
    n.add("Store", "tank", bus="h2", e_nom=331.4)
    system, hours = read_system(n, priority=["hub", "x", "h2"]), 504
    repairs = {"wind": 17, "grid": 7, "link:e0": 10, "link:e1": 9, "link:syn": 33}
    repairs["store:tank"] = 4
    later = {
        "wind": [373, 388],
        "grid": [81, 87, 177, 204],
        "link:e0": [47, 85, 141, 159, 298, 364, 391, 407, 498, 504],
        "link:e1": [250, 287, 431, 433, 462, 504],
        "link:syn": [89, 147, 156, 163, 464, 494],
        "store:tank": [354, 369],
    }

    def lost(running, full):
        down = {}
        for m, repair in repairs.items():
            down[m] = np.zeros(hours, dtype=bool)
            down[m][: 0 if m in running else repair] = True
            for a, z in zip(later[m][::2], later[m][1::2]):
                down[m][a:z] = True
        account = P.Dispatch(system).run(down, np.resize(system.year, hours), full=full)
        return float((account.short["h2"] - account.made_up["h2"]).sum())

    chains = [G.Chain("machine", SimpleNamespace(name=m), (m,)) for m in repairs]
    (state,) = G._states(system, system.products["h2"][0], chains)
    worst, found = lost(state, 0.0), lost({"link:e0", "link:e1"}, 0.53)
    assert worst < found < 1.05 * worst
    assert found < worst + 720 * 21.9


def test_the_hours_already_served_leave_room_for_the_solvers_error():
    """System 363 had hours without a plan while the slack of a served hour was as small as that error."""
    rng, hours = np.random.default_rng(363), 216
    system = _random_system(rng)
    chain = SimpleNamespace(q=0.08, mttr_hours=20.0, name="any")
    down = {
        m.name: G._path(rng, chain, hours, bool(rng.random() < 0.5))
        for m in system.machines
    }
    account = P.Dispatch(system).run(down, np.resize(system.year, hours), full=0.0)
    assert np.isfinite(account.levels).all()


def test_a_store_outage_moves_no_contract_to_another_product():
    """System 1017: h2 and what is made of it are both missed for days. With a tie between their make-ups, more outages
    of the store brought the second product 7 % of its contract that h2 then went without."""
    rng, hours = np.random.default_rng(1017), 504
    system = _random_system(rng)
    dispatch, h = P.Dispatch(system), np.resize(system.year, hours)
    some = SimpleNamespace(q=0.05, mttr_hours=15.0, name="any")
    more = SimpleNamespace(q=0.15, mttr_hours=25.0, name="any")
    down = {m.name: G._path(rng, some, hours, False) for m in system.machines}
    extra = {m.name: G._path(rng, more, hours, False) for m in system.machines}

    def made_up(outages):
        account = dispatch.run(outages, h)
        return {p: float(account.made_up[p].sum()) for p in system.products}

    name = "store:tank"
    before, after = made_up(down), made_up({**down, name: down[name] | extra[name]})
    contract = system.demand[system.products["nh3"][0]][h].sum()
    assert before["h2"] > 1000.0 > 100.0 > before["nh3"]
    assert abs(after["nh3"] - before["nh3"]) < 0.01 * contract


# ── chains and outages too rare to be drawn ───────────────────────────────


def test_a_chain_from_a_known_state_forgets_it_as_a_markov_chain_does():
    """Down at first: the chance to be down is q + (1 - q) x (1 - both odds)^h."""
    from services.adequacy.mc import transition_probs

    unit = SimpleNamespace(name="m", q=0.2, mttr_hours=10.0)
    odds = transition_probs(unit.q, unit.mttr_hours, name="m")
    keeps = 1.0 - odds.p_fail - odds.p_repair
    rng = np.random.default_rng(5)
    for out in (True, False):
        paths = np.array([G._path(rng, unit, 60, out) for _ in range(6000)])
        assert np.all(paths[:, 0] == out)
        expected = unit.q + (float(out) - unit.q) * keeps ** np.arange(60)
        assert np.abs(paths.mean(axis=0) - expected).max() < 0.03


@pytest.mark.parametrize(
    "q, repair", [(0.4, 1.0), (0.45, 1.2), (0.01, 1.0), (0.5, 1.0)]
)
def test_with_short_repairs_the_worst_start_is_as_bad_as_either(q, repair):
    """Out now can mean back in the next hour. In every hour the path is out at least as often as from both starts."""
    from services.adequacy.mc import transition_probs

    unit = SimpleNamespace(name="m", q=q, mttr_hours=repair)
    odds = transition_probs(q, repair, name="m")
    keeps = 1.0 - odds.p_fail - odds.p_repair
    assert keeps < 0.0
    rng, hour = np.random.default_rng(6), np.arange(30)
    from_out, from_in = q + (1 - q) * keeps**hour, q - q * keeps**hour
    worst = np.mean([G._path(rng, unit, 30, True) for _ in range(6000)], axis=0)
    best = np.mean([G._path(rng, unit, 30, False) for _ in range(6000)], axis=0)
    assert np.all(worst > np.maximum(from_out, from_in) - 0.025)
    assert np.all(best < np.minimum(from_out, from_in) + 0.025)
    if keeps > -0.9:
        # Once both have met, it is the usual chain again.
        assert worst[-1] == pytest.approx(q, abs=0.05)
        assert best[-1] == pytest.approx(q, abs=0.05)


def _pair():
    """Two electrolysers of half the size, each enough for half the contract."""
    n = _hub(0.0)
    n.links["p_nom"] /= 2.0
    row = n.links.loc["electrolyser"]
    n.add(
        "Link", "second", **{k: row[k] for k in ("bus0", "bus1", "p_nom", "efficiency")}
    )
    n.links[["outage_rate_value", "mttr_hours"]] = 0.02, 48.0
    n.links["outage_rate_basis"] = "FOR"
    return n


def _room(beta: float = 0.5):
    from services.adequacy.common_cause import CommonCauseGroup

    members = ("link:electrolyser", "link:second")
    return CommonCauseGroup("room", "shared_switchgear", members, beta)


def test_a_common_cause_is_one_chain_that_takes_out_all_its_members():
    machines = read_system(_pair()).machines
    alone = chains_of(machines)
    assert [(c.kind, c.machines) for c in alone] == [
        ("machine", ("link:electrolyser",)),
        ("machine", ("link:second",)),
    ]
    *own, event = chains_of(machines, [_room()])
    assert [c.machines for c in own] == [c.machines for c in alone]
    assert event.kind == "event"
    assert event.machines == ("link:electrolyser", "link:second")
    assert all(0.0 < c.chain.q < 0.02 for c in own)


def test_a_machine_that_never_fails_has_no_chain_but_keeps_its_common_cause():
    """Else the worst state would begin with it out."""
    n = _pair()
    n.links.loc["second", "outage_rate_value"] = 0.0
    machines = read_system(n).machines
    assert [c.machines for c in chains_of(machines)] == [("link:electrolyser",)]
    assert [c.machines for c in chains_of(machines, [_room()])] == [
        ("link:electrolyser",),
        ("link:electrolyser", "link:second"),
    ]


def test_a_common_cause_that_only_hurts_is_on_at_first():
    system = read_system(_pair())
    chains = chains_of(system.machines, [_room()])
    assert G._states(system, system.products["h2"][0], chains) == [frozenset()]


def test_a_common_cause_is_on_or_off_at_first_as_the_state_says():
    system = read_system(_pair(), terms=[ProductTerms("h2", make_up_hours=0)])
    event = chains_of(system.machines, [_room()])[-1]
    dispatch = P.Dispatch(system)

    def missed(*running):
        task, seed = (0, 0, frozenset(running)), np.random.SeedSequence(1)
        return G._worst_year([event], seed, 0, dispatch, task)["h2"][0] / CONTRACT

    on, off = missed(), missed(("event", "room"))
    # Both machines are out in every hour of the cause, so what is missed is whole hours of the contract.
    assert on == pytest.approx(round(on), abs=1e-6)
    assert on != off


def _with_synthesis(q: float = 0.02):
    """Hydrogen, and ammonia made of it: a failure of the synthesis leaves more hydrogen for its own contract."""
    n = _failing(q=q, mttr=10.0)
    n.add("Bus", "nh3", carrier="NH3")
    data = {"outage_rate_value": q, "outage_rate_basis": "FOR", "mttr_hours": 500.0}
    n.add("Link", "syn", bus0="h2", bus1="nh3", p_nom=5.0, efficiency=0.8, **data)
    n.add("Load", "nh3", bus="nh3", p_set=2.0)
    return read_system(n)


def test_a_common_cause_of_a_helping_and_a_hurting_machine_is_tried_both_ways():
    from services.adequacy.common_cause import CommonCauseGroup

    system = _with_synthesis()
    bus = system.products["h2"][0]
    group = CommonCauseGroup(
        "room", "shared_switchgear", ("link:electrolyser", "link:syn"), 0.3
    )
    alone, both = chains_of(system.machines), chains_of(system.machines, [group])
    assert G._states(system, bus, alone) == [frozenset({"link:syn"})]
    assert set(G._states(system, bus, both)) == {
        frozenset({"link:syn"}),
        frozenset({"link:syn", ("event", "room")}),
    }
    only = [G.Chain("event", SimpleNamespace(name="room"), ("link:syn",))]
    assert G._states(system, bus, only) == [frozenset({"link:syn", ("event", "room")})]


def test_a_machine_without_an_outage_is_not_tried_both_ways():
    system = _with_synthesis()
    assert G._states(system, system.products["h2"][0], []) == [frozenset()]


def test_the_worst_state_owes_every_contract_in_the_order_it_was_missed(monkeypatch):
    """The last hours before the start, the latest one last, for each product as long as its make-up period."""
    n = _failing()
    n.loads_t.p_set["offtake"] = pd.Series(np.arange(24.0) + 1, n.snapshots)
    system = read_system(n, terms=[ProductTerms("h2", make_up_hours=50)])
    dispatch, seen = P.Dispatch(system), []

    def run(down, hours, *, full, owed, stopped):
        assert stopped  # every unit waits for its supply
        seen.append((hours, full, owed))
        zero = {"h2": np.zeros(hours.size)}
        return P.Account(zero, zero, zero, np.zeros(0), {}, {})

    monkeypatch.setattr(dispatch, "run", run)
    G._worst_year([], np.random.SeedSequence(1), 50, dispatch, (5, 0, frozenset()))
    ((hours, full, owed),) = seen
    assert full == 0.0 and hours.size == YEAR + 50
    round_the_year = system.demand[system.products["h2"][0]][system.year]
    expected = round_the_year[np.arange(5 - 50, 5) % YEAR]
    np.testing.assert_array_equal(owed["h2"], expected)
    np.testing.assert_array_equal(hours[:3], system.year[5:8])


def test_a_range_ends_at_nothing_and_everything_and_needs_two_years():
    assert G.share_range(np.ones(20), 1.0, 0.1)[1] == 1.0
    assert G.share_range(np.zeros(20), 0.02, 0.0)[0] == 0.0
    assert G.share_range(np.zeros(2), 0.02, 0.0)[1] <= 0.04
    with pytest.raises(ValueError, match="two years"):
        G.share_range(np.zeros(1), 0.02, 0.0)


def test_an_outage_is_too_rare_when_the_runs_hold_too_few_of_it():
    from services.adequacy.rare_outages import MIN_DRAWN, touch_probability

    chains = [
        G.Chain("machine", SimpleNamespace(name=x, q=q, mttr_hours=100.0), (x,))
        for x, q in (("often", 0.02), ("rare", 1e-6))
    ]
    chance = touch_probability(1e-6, 100.0, YEAR)
    often, rare = G.too_rare(chains, 400, YEAR)
    assert (often, rare) == (0.0, chance)
    enough = int(np.ceil(MIN_DRAWN / chance)) + 1
    assert G.too_rare(chains, enough, YEAR) == [0.0, 0.0]


@pytest.mark.parametrize("looks", [1, 10])
def test_the_line_of_the_rare_outages_by_hand(monkeypatch, looks):
    """W without the rare machines; their line is their chance x W with them, and each W has half of W's error."""
    rng = np.random.default_rng(3)
    base, more = rng.exponential(0.01, (2, 5)), rng.exponential(0.04, (2, 5))
    asked = []

    def worst_years(system, chains, spread, *, seed):
        asked.append(list(chains))
        values = more if len(chains) == 3 else base
        return {"h2": {"in_time": (values, 0.0), "with_make_up": (values / 2, 0.1)}}

    monkeypatch.setattr(G, "worst_years", worst_years)
    error = G.ERRORS[2] / looks

    found = G.product_lines(None, "ab", [0.0, 0.0], None, seed=None, looks=looks)["h2"]
    assert asked == [["a", "b"]]
    assert found["in_time"] == (G.worst_end(base, error), 0.0)
    assert found["with_make_up"] == (G.worst_end(base / 2, error, 0.1), 0.0)

    asked.clear()
    rare = [0.0, 0.003, 0.002]
    found = G.product_lines(None, "abc", rare, None, seed=None, looks=looks)["h2"]
    assert asked == [["a"], ["a", "b", "c"]]
    half = error / 2.0
    assert found["in_time"] == (
        G.worst_end(base, half),
        pytest.approx(0.005 * G.worst_end(more, half)),
    )
    assert found["with_make_up"] == (
        G.worst_end(base / 2, half, 0.1),
        pytest.approx(0.005 * G.worst_end(more / 2, half, 0.1)),
    )
