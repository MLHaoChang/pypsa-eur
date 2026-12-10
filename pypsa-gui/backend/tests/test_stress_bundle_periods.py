"""DC coherence C#01 (GK A C1-1..C1-4): the stress bundle on a multi-period
network, one representative set per investment period, and its refusal in
plain words when the time base cannot host it."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import stress as ST
from services.adequacy import stress_bundle as SB
from services.study_chain import bundle as B

YEAR = pd.date_range("2030-01-01", periods=8760, freq="h")
PERIODS = (2030, 2035)
#: Distinct, non-unit load scales per period (GK A C1-1).
SCALES = {2030: 0.6, 2035: 2.4}
SCENARIOS = [
    {
        "id": "heatwave",
        "name": "Heatwave",
        "kind": "parametric",
        "frequency_per_year": 2.0,
        "electrical_load_multiplier": 1.12,
        "renewable_availability_multiplier": 0.85,
    },
    {
        "id": "dark",
        "name": "Dark, still week",
        "kind": "parametric",
        "frequency_per_year": 2.0,
        "electrical_load_multiplier": 1.0,
        "renewable_availability_multiplier": 0.1,
    },
]
CONFIG = {"samples": 40}


def _profiles(seed: int, scale: float, steps: pd.DatetimeIndex):
    """A noisy diurnal load, scaled, and a noisy solar shape. Each period has
    its own noise, so its days rank differently from the other period's."""
    rng = np.random.default_rng(seed)
    h = np.arange(len(steps))
    load = scale * (20 + 5 * np.sin(2 * np.pi * h / 24) + rng.normal(0, 4, len(h)))
    pv = np.clip(np.sin(2 * np.pi * (h % 24 - 6) / 24), 0, None) * rng.uniform(
        0.0, 1, len(h)
    )
    return load, pv


def _single(load, pv, steps=YEAR):
    n = pypsa.Network()
    n.set_snapshots(steps)
    n.add("Bus", "el", carrier="AC")
    n.add("Load", "dc", bus="el", p_set=pd.Series(load, index=steps))
    n.add("Generator", "pv", bus="el", p_nom=15.0, p_max_pu=pd.Series(pv, index=steps))
    return n


def _staged(steps=YEAR):
    """Two investment periods, each the same calendar timestamps (as the
    staged template repeats its time base in each period)."""
    n = pypsa.Network()
    snaps = pd.MultiIndex.from_product([list(PERIODS), steps])
    n.set_snapshots(snaps)
    n.investment_periods = list(PERIODS)
    n.add("Bus", "el", carrier="AC")
    loads, pvs = [], []
    for i, p in enumerate(PERIODS):
        load, pv = _profiles(11 + i, SCALES[p], steps)
        loads.append(load)
        pvs.append(pv)
    n.add(
        "Load",
        "dc",
        bus="el",
        p_set=pd.Series(np.concatenate(loads), index=n.snapshots),
    )
    n.add(
        "Generator",
        "pv",
        bus="el",
        p_nom=15.0,
        p_max_pu=pd.Series(np.concatenate(pvs), index=n.snapshots),
    )
    return n


@pytest.fixture(scope="module")
def staged():
    return _staged()


@pytest.fixture(scope="module")
def project(tmp_path_factory, staged):
    d = tmp_path_factory.mktemp("staged")
    ST.save_scenarios(d, SCENARIOS)
    import json

    raw = json.loads((d / ST.SIDECAR_NAME).read_text())
    raw["bundle"] = {**SB.DEFAULT_BUNDLE, **CONFIG}
    (d / ST.SIDECAR_NAME).write_text(json.dumps(raw))
    return d


@pytest.fixture(scope="module")
def bundles(staged, project):
    return SB.bundles_by_period(staged, project)


def test_a_multi_period_network_without_a_period_is_still_refused(staged):
    with pytest.raises(ValueError, match="single-period"):
        SB.year_from_network(staged)


def test_each_periods_year_comes_from_its_own_snapshots_and_weights(staged):
    for i, p in enumerate(PERIODS):
        own = SB.year_from_network(_single(*_profiles(11 + i, SCALES[p], YEAR)))
        got = SB.year_from_network(staged, p)
        assert np.array_equal(got.load, own.load)
        assert np.array_equal(got.renew, own.renew)
        assert np.array_equal(got.weight, own.weight)
        assert [(m[0], m[1], m[3]) for m in got.months] == [
            (m[0], m[1], m[3]) for m in own.months
        ]


def test_an_unknown_period_is_refused_by_name(staged):
    with pytest.raises(ValueError, match="period 2040: the network has no such"):
        SB.year_from_network(staged, 2040)


def test_one_set_per_period_ranked_by_that_periods_own_net_load(bundles):
    assert list(bundles) == list(PERIODS)
    picks = {p: [m["sample"] for m in b["members"]] for p, b in bundles.items()}
    # Ranked by its own net load, the later period picks other samples than a
    # ranking taken from the first period would.
    assert picks[2030] != picks[2035]
    for b in bundles.values():
        sev = [m["severity_mwh"] for m in b["members"]]
        assert sev == sorted(sev)
        assert abs(sum(m["probability"] for m in b["members"]) - 1) < 1e-9
    assert (
        bundles[2035]["members"][0]["severity_mwh"]
        > bundles[2030]["members"][2]["severity_mwh"]
    )


def test_the_members_are_reproducible_from_the_stated_seed(staged, project, bundles):
    assert SB.bundles_by_period(staged, project) == bundles


def test_a_periods_member_touches_that_periods_hours_only(staged, bundles):
    for p in PERIODS:
        other = next(q for q in PERIODS if q != p)
        worst = bundles[p]["members"][2]
        assert any(e["stress_id"] for e in worst["time_base"])
        n = staged.copy()
        notes = B.apply_stress_member(n, worst, SCENARIOS, p)
        assert notes and all(
            f"period {p}, 20" in s and "(" not in s for s in notes
        )  # the period, then the window's first timestamp (not a tuple)
        changed = []
        for frame, attr in (("loads_t", "p_set"), ("generators_t", "p_max_pu")):
            before = getattr(getattr(staged, frame), attr)
            after = getattr(getattr(n, frame), attr)
            assert after.loc[other].equals(before.loc[other])
            changed.append(not after.loc[p].equals(before.loc[p]))
        assert any(changed)


def test_overrides_apply_each_periods_member_to_its_own_hours(staged, bundles):
    member = {B.BY_PERIOD: {p: b["members"][2] for p, b in bundles.items()}}
    n = staged.copy()
    notes = B.apply_overrides(
        n, {B.STRESS_MEMBER: "worst"}, member=member, scenarios=SCENARIOS
    )
    assert {p for p in PERIODS if any(f"period {p}, " in s for s in notes)} == set(
        PERIODS
    )
    by_hand = staged.copy()
    for p in PERIODS:
        B.apply_stress_member(by_hand, member[B.BY_PERIOD][p], SCENARIOS, p)
    assert n.loads_t.p_set.equals(by_hand.loads_t.p_set)


def test_a_multi_period_member_without_its_period_is_refused(staged, bundles):
    with pytest.raises(B.BundleError, match="names its period"):
        B.apply_stress_member(staged.copy(), bundles[2030]["members"][0], SCENARIOS)


def test_the_single_period_path_is_unchanged(project):
    n = _single(*_profiles(11, 1.0, YEAR))
    assert SB.bundles_by_period(n, project) == {None: SB.bundle_for_project(n, project)}
    assert SB.periods_of(n) == [None]


def test_the_basis_line_names_the_periods():
    line = B.basis_assumption(PERIODS)
    assert line["value"] == "one set per investment period (2030, 2035)"
    assert line["item"] == "Stress bundle basis"


# ── refusals in plain words (GK A C1-2, C1-3) ─────────────────────────────


def test_a_representative_week_is_refused_naming_the_period_and_the_month(project):
    week = pd.date_range("2030-07-01", periods=168, freq="h")
    with pytest.raises(ValueError) as got:
        SB.bundles_by_period(_staged(week), project)
    text = B.bundle_refusal(got.value)
    assert "period 2030" in text and "2030-07 is a partial month" in text
    assert text.endswith(B.BUNDLE_NEXT_ACTION)
    assert "internal error" not in text and "stress bundle:" not in text


def test_unreadable_stress_settings_name_their_own_next_action():
    text = B.bundle_refusal(ST.StressValidationError("bundle: method must be one of"))
    assert "stress settings" in text and text.endswith(B.SETTINGS_NEXT_ACTION)


def test_a_single_period_refusal_names_no_investment_period():
    text = B.bundle_refusal(
        ValueError("stress bundle: 2030-07 is a partial month (7 of 31 whole days)")
    )
    assert "investment period" not in text and "hourly" not in text
    assert "(2030-07 is a partial month (7 of 31 whole days))" in text


def test_a_single_period_refusal_carries_no_period_prefix():
    """Master's wording, byte for byte: no "period None:" in front."""
    short = YEAR[:-24]
    n = _single(*_profiles(11, 1.0, short), steps=short)  # 30 of 31 December days
    with pytest.raises(ValueError) as got:
        SB.year_from_network(n)
    assert (
        str(got.value)
        == "stress bundle: 2030-12 is a partial month (30 of 31 whole days)"
    )


def test_a_period_on_a_single_period_network_is_refused():
    n = _single(*_profiles(11, 1.0, YEAR))
    with pytest.raises(
        ValueError, match="period 2030: the network has no investment periods"
    ):
        SB.year_from_network(n, 2030)
    with pytest.raises(B.BundleError, match="no investment period 2030"):
        B.apply_stress_member(n, {"time_base": []}, SCENARIOS, 2030)
