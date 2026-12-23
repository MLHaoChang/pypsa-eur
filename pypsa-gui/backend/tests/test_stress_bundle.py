"""DC study chain issue 11 (owner decision DC-CHAIN-D7): the stress bundle of
three named members, best, average and worst, from the clustered year plus the
parametric class-C scenarios."""

from __future__ import annotations

import copy
import json
import pathlib

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import stress as ST
from services.adequacy import stress_bundle as B

YEAR = pd.date_range("2030-01-01", periods=8760, freq="h")
#: The bundle defaults, written out (a template sidecar must carry exactly these).
DEFAULTS = {
    "seed": 20261203,
    "samples": 200,
    "method": "quantile",
    "quantiles": [0.1, 0.5, 0.9],
    "probabilities": [0.3, 0.4, 0.3],
    "event_days": 7,
    "members": [
        {"id": "best", "name": "Best"},
        {"id": "average", "name": "Average"},
        {"id": "worst", "name": "Worst"},
    ],
}
TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "project_templates"
HEAT = {
    "id": "heatwave",
    "name": "Heatwave",
    "kind": "parametric",
    "frequency_per_year": 0.3,
    "electrical_load_multiplier": 1.12,
    "renewable_availability_multiplier": 0.85,
}
DARK = {
    "id": "dark",
    "name": "Dark, still week",
    "kind": "parametric",
    "frequency_per_year": 0.5,
    "electrical_load_multiplier": 1.0,
    "renewable_availability_multiplier": 0.1,
}


def _net(load=None, pv=None, snapshots=YEAR):
    n = pypsa.Network()
    n.set_snapshots(snapshots)
    n.add("Bus", "el", carrier="AC")
    rng = np.random.default_rng(7)
    h = np.arange(len(snapshots))
    if load is None:
        load = 20 + 5 * np.sin(2 * np.pi * h / 24) + rng.normal(0, 2, len(h))
    if pv is None:
        pv = np.clip(np.sin(2 * np.pi * (h % 24 - 6) / 24), 0, None) * rng.uniform(
            0.2, 1, len(h)
        )
    n.add("Load", "dc", bus="el", p_set=pd.Series(load, index=snapshots))
    n.add(
        "Generator", "pv", bus="el", p_nom=15.0, p_max_pu=pd.Series(pv, index=snapshots)
    )
    return n


@pytest.fixture(scope="module")
def year():
    return B.year_from_network(_net())


@pytest.mark.parametrize("method", B.METHODS)
def test_members_are_ordered_by_severity_and_probabilities_sum_to_one(year, method):
    bundle = B.build_bundle(year, [HEAT, DARK], {"method": method})
    members = bundle["members"]
    assert [m["id"] for m in members] == ["best", "average", "worst"]
    sev = [m["severity_mwh"] for m in members]
    assert sev[0] < sev[1] < sev[2]
    assert sum(m["probability"] for m in members) == pytest.approx(1.0, abs=1e-12)
    if method == "quantile":
        assert [m["probability"] for m in members] == [0.3, 0.4, 0.3]
    else:  # the bins' shares of 200 samples, cut at 0.3 and 0.7
        assert [m["probability"] for m in members] == [60 / 200, 80 / 200, 60 / 200]
    assert members[0]["seed"] != members[2]["seed"]


def test_quantile_members_sit_at_their_ranks(year):
    cfg = B.validate_bundle_config({"samples": 11})
    bundle = B.build_bundle(year, [HEAT, DARK], cfg)
    sev = sorted(
        B.draw_sample(year, [HEAT, DARK], cfg, s)["severity_mwh"] for s in range(11)
    )
    # P10, P50, P90 of 11 samples are ranks round(1.0), 5 and round(9.0).
    assert [m["severity_mwh"] for m in bundle["members"]] == [sev[1], sev[5], sev[9]]


def test_sample_average_member_is_nearest_its_bin_mean(year):
    cfg = B.validate_bundle_config({"samples": 10, "method": "sample_average"})
    sev = sorted(
        B.draw_sample(year, [HEAT, DARK], cfg, s)["severity_mwh"] for s in range(10)
    )
    bundle = B.build_bundle(year, [HEAT, DARK], cfg)
    for m, (lo, hi) in zip(bundle["members"], ((0, 3), (3, 7), (7, 10))):
        b = np.array(sev[lo:hi])
        assert m["severity_mwh"] == b[np.argmin(np.abs(b - b.mean()))]
        assert m["probability"] == (hi - lo) / 10


def test_a_member_is_reproducible_from_its_seed(year):
    bundle = B.build_bundle(year, [HEAT, DARK], None)
    again = B.build_bundle(B.year_from_network(_net()), [HEAT, DARK], None)
    assert again == bundle
    for m in bundle["members"]:
        seed, sample = m["seed"]
        rebuilt = B.draw_sample(year, [HEAT, DARK], {"seed": seed}, sample)
        assert rebuilt == {k: m[k] for k in rebuilt}
    # A fixed pair of seeds draws different days (pinned).
    first = [p["date"] for p in B.draw_sample(year, [HEAT, DARK], {}, 0)["time_base"]]
    other = [
        p["date"]
        for p in B.draw_sample(year, [HEAT, DARK], {"seed": 1}, 0)["time_base"]
    ]
    assert first[:3] == ["2030-01-31", "2030-02-24", "2030-03-21"]
    assert other[:3] == ["2030-01-15", "2030-02-15", "2030-03-27"]


def test_time_base_is_a_day_per_month_weighted_to_the_year(year):
    sample = B.draw_sample(year, [HEAT, DARK], {}, 0)
    tb = sample["time_base"]
    assert sum(p["weight_days"] for p in tb) == pytest.approx(365.0)
    assert [p["month"] for p in tb if p["stress_id"] is None] == [
        f"2030-{m:02d}" for m in range(1, 13)
    ]
    for p in tb:
        assert p["date"][:7] == p["month"]
        assert pd.Timestamp(p["start"]).hour == 0


def test_a_certain_event_splits_every_month_and_scales_net_load():
    # Constant 10 MW load and no renewables: a hit is certain each month
    # (365 events a year); the stressed days run at 1.5x the load.
    n = _net(load=np.full(8760, 10.0), pv=np.zeros(8760))
    always = {**HEAT, "frequency_per_year": 365, "electrical_load_multiplier": 1.5}
    sample = B.draw_sample(B.year_from_network(n), [always, DARK], {"event_days": 7}, 3)
    stressed = [p for p in sample["time_base"] if p["stress_id"]]
    assert [p["stress_id"] for p in stressed] == ["heatwave"] * 12
    assert all(p["weight_days"] == 7 and p["load_multiplier"] == 1.5 for p in stressed)
    assert sample["severity_mwh"] == pytest.approx(24 * (10 * (365 - 84) + 15 * 84))
    assert sample["peak_net_load_mw"] == 15.0
    assert sample["renewable_yield_mwh"] == 0.0


def test_a_rare_event_almost_never_hits():
    rare = {**DARK, "frequency_per_year": 1e-9}
    year = B.year_from_network(_net())
    hits = [
        p
        for s in range(50)
        for p in B.draw_sample(year, [rare], {}, s)["time_base"]
        if p["stress_id"]
    ]
    assert hits == []


def test_renewable_yield_and_net_load_use_the_availability_multiplier():
    n = _net(load=np.full(8760, 10.0), pv=np.full(8760, 0.5))  # 7.5 MW of PV
    always = {
        **DARK,
        "frequency_per_year": 365,
        "renewable_availability_multiplier": 0.2,
    }
    s = B.draw_sample(B.year_from_network(n), [always], {"event_days": 28}, 0)
    stressed_days = sum(p["weight_days"] for p in s["time_base"] if p["stress_id"])
    assert stressed_days == 12 * 28
    plain = 365 - stressed_days
    assert s["renewable_yield_mwh"] == pytest.approx(
        24 * (7.5 * plain + 1.5 * stressed_days)
    )
    assert s["severity_mwh"] == pytest.approx(24 * (2.5 * plain + 8.5 * stressed_days))


def test_clustered_year_is_reported_with_its_rank(year):
    bundle = B.build_bundle(year, [HEAT, DARK], None)
    ref = bundle["clustered_year"]
    assert len(ref["time_base"]) == 12
    assert all(p["stress_id"] is None for p in ref["time_base"])
    assert 0.0 <= ref["severity_rank"] <= 1.0


def test_profiles_scenarios_are_named_and_not_sampled(year):
    prof = {
        "id": "climate",
        "name": "Climate year",
        "kind": "profiles",
        "frequency_per_year": 1,
    }
    bundle = B.build_bundle(year, [prof], None)
    assert bundle["notes"] == [
        "profiles scenario 'climate' is not sampled (it swaps whole series)"
    ]
    assert all(
        p["stress_id"] is None for m in bundle["members"] for p in m["time_base"]
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"probabilities": [0.3, 0.4, 0.4]},
        {"probabilities": [0.0, 0.5, 0.5]},
        {"quantiles": [0.5, 0.1, 0.9]},
        {"quantiles": [0.0, 0.5, 0.9]},
        {"quantiles": [0.1, 0.5]},
        {"method": "mean"},
        {"seed": True},
        {"seed": 1.5},
        {"samples": 2, "method": "sample_average"},
        {"event_days": 0},
        {"members": [{"id": "best", "name": "Best"}] * 3},
        {
            "members": [
                {"id": "Best", "name": "x"},
                {"id": "a", "name": "y"},
                {"id": "b", "name": "z"},
            ]
        },
        [],
    ],
)
def test_bad_bundle_settings_are_refused(bad):
    with pytest.raises(ST.StressValidationError):
        B.validate_bundle_config(bad)


def test_year_refusals():
    with pytest.raises(ValueError, match="divides a day"):
        B.year_from_network(
            _net(snapshots=pd.date_range("2030-01-01", periods=500, freq="7h"))
        )
    snaps = YEAR[(YEAR.month != 2) | (YEAR.hour < 12)]  # February has no whole day
    with pytest.raises(ValueError, match="2030-02 has no whole day"):
        B.year_from_network(_net(snapshots=snaps))


# ── the templates' sidecars ───────────────────────────────────────────────


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_template_sidecar_carries_the_bundle_defaults(tid):
    raw = json.loads((TEMPLATES / tid / ST.SIDECAR_NAME).read_text())
    assert raw["bundle"] == DEFAULTS
    assert ST.load_bundle_config(TEMPLATES / tid) == DEFAULTS


def test_only_the_datacenter_templates_write_a_bundle(tmp_path):
    from project_templates import eh_templates as T

    T.write_sidecars(tmp_path / "dc", "eh_datacenter")
    T.write_sidecars(tmp_path / "mg", "eh_microgrid")
    assert (
        json.loads((tmp_path / "dc" / ST.SIDECAR_NAME).read_text())["bundle"]
        == DEFAULTS
    )
    assert "bundle" not in json.loads((tmp_path / "mg" / ST.SIDECAR_NAME).read_text())


def test_a_scenario_save_keeps_the_bundle(tmp_path):
    bundle = {**copy.deepcopy(B.DEFAULT_BUNDLE), "seed": 5}
    (tmp_path / ST.SIDECAR_NAME).write_text(
        json.dumps({"__schema__": ST.SCHEMA, "scenarios": [HEAT], "bundle": bundle})
    )
    ST.save_scenarios(tmp_path, [DARK])
    raw = json.loads((tmp_path / ST.SIDECAR_NAME).read_text())
    assert raw["scenarios"] == [DARK] and raw["bundle"] == bundle
    assert ST.load_bundle_config(tmp_path)["seed"] == 5


def test_bundle_config_reads(tmp_path):
    assert ST.load_bundle_config(tmp_path) == DEFAULTS  # no sidecar: defaults
    ST.save_scenarios(tmp_path, [HEAT])
    assert "bundle" not in json.loads((tmp_path / ST.SIDECAR_NAME).read_text())
    assert ST.load_bundle_config(tmp_path) == DEFAULTS
    (tmp_path / ST.SIDECAR_NAME).write_text(
        json.dumps(
            {"__schema__": ST.SCHEMA, "scenarios": [], "bundle": {"method": "mean"}}
        )
    )
    with pytest.raises(ST.StressValidationError, match="method"):
        ST.load_bundle_config(tmp_path)
    (tmp_path / ST.SIDECAR_NAME).write_text("{not json")
    with pytest.raises(ST.StressValidationError, match="unreadable"):
        ST.load_bundle_config(tmp_path)


def test_template_year_bundle():
    """The data-centre template's week tiled to a seasonal year (issue 10's
    fixture) gives three distinct members and the clustered year."""
    from tests.test_linked_days_fidelity import _dc_year

    tid = TEMPLATES / "eh_datacenter"
    bundle = B.bundle_for_project(_dc_year(), tid)
    sev = [m["severity_mwh"] for m in bundle["members"]]
    assert sev == sorted(sev) and sev[0] < sev[2]
    assert all(m["renewable_yield_mwh"] > 0 for m in bundle["members"])
    assert {p["stress_id"] for m in bundle["members"] for p in m["time_base"]} >= {
        "heatwave"
    }


# ── GK A (43) plan conditions ─────────────────────────────────────────────


def test_renewables_are_the_generators_the_parametric_mutation_scales():
    """C1: one membership rule. A unit with occurrence data (gas) or off the
    electrical buses (solar heat) is out of R(t) and out of the mutation."""
    n = _net(load=np.full(8760, 10.0), pv=np.full(8760, 0.5))
    n.add("Generator", "ocgt", bus="el", carrier="gas", p_nom=5.0, p_max_pu=0.9)
    n.add("Bus", "heat", carrier="heat")
    n.add(
        "Generator",
        "solar_th",
        bus="heat",
        p_nom=3.0,
        p_max_pu=pd.Series(0.5, index=YEAR),
    )
    assert ST.profile_borne_generators(n, {"el"}) == ["pv"]
    year = B.year_from_network(n)
    assert np.allclose(year.renew, 15.0 * 0.5)
    undo = ST._parametric_mutate({**DARK, "renewable_availability_multiplier": 0.5})(n)
    try:
        assert n.generators_t.p_max_pu["pv"].iloc[0] == 0.25
        assert n.generators_t.p_max_pu["solar_th"].iloc[0] == 0.5
        assert n.generators.at["ocgt", "p_max_pu"] == 0.9
    finally:
        undo()


def test_a_weather_stress_reaches_a_solar_park_with_failure_data():
    """Its failures and its weather are two things: a dark month dims it whether or not it can also fail."""
    n = _net(load=np.full(8760, 10.0), pv=np.full(8760, 0.5))
    n.generators.loc["pv", "carrier"] = "solar"
    n.generators.loc["pv", "outage_rate_value"] = 0.02
    n.generators.loc["pv", "mttr_hours"] = 50.0
    n.add("Generator", "ocgt", bus="el", carrier="gas", p_nom=5.0, p_max_pu=0.9)
    assert ST.profile_borne_generators(n, {"el"}) == ["pv"]
    assert np.allclose(B.year_from_network(n).renew, 15.0 * 0.5)
    undo = ST._parametric_mutate({**DARK, "renewable_availability_multiplier": 0.5})(n)
    assert n.generators_t.p_max_pu["pv"].iloc[0] == 0.25
    undo()
    year = {"pv": [0.1] * 8760, "ocgt": [0.1] * 8760}
    undo = ST._profiles_mutate({**DARK, "generators_p_max_pu": year})(n)
    assert n.generators_t.p_max_pu["pv"].iloc[0] == 0.1
    assert n.generators.at["ocgt", "p_max_pu"] == 0.9
    undo()
    # Declared to include its outages, the profile is a fleet statistic, not a weather year.
    n.generators["p_max_pu_includes_outages"] = n.generators.index == "pv"
    assert ST.profile_borne_generators(n, {"el"}) == []


def test_time_base_follows_the_years_real_days_and_steps():
    """C2: a leap year has 366 days; a 15-minute axis weighs its steps in hours."""
    leap = pd.date_range("2032-01-01", periods=366 * 24, freq="h")
    s = B.draw_sample(
        B.year_from_network(_net(np.full(len(leap), 10.0), np.zeros(len(leap)), leap)),
        [],
        {},
        0,
    )
    assert sum(p["weight_days"] for p in s["time_base"]) == pytest.approx(366.0)
    assert s["severity_mwh"] == pytest.approx(10.0 * 366 * 24)
    q = pd.date_range("2030-01-01", periods=365 * 96, freq="15min")
    n = _net(np.full(len(q), 10.0), np.zeros(len(q)), q)
    n.snapshot_weightings.loc[:, :] = 0.25
    s = B.draw_sample(B.year_from_network(n), [], {}, 0)
    assert sum(p["weight_days"] for p in s["time_base"]) == pytest.approx(365.0)
    assert s["severity_mwh"] == pytest.approx(10.0 * 8760)


def test_partial_and_multi_period_years_are_refused():
    snaps = YEAR[YEAR.normalize() != pd.Timestamp("2030-02-10")]
    with pytest.raises(
        ValueError, match="2030-02 is a partial month \\(27 of 28 whole days\\)"
    ):
        B.year_from_network(_net(snapshots=snaps))
    n = _net()
    n.set_investment_periods([2030, 2040])
    with pytest.raises(ValueError, match="single-period"):
        B.year_from_network(n)
    with pytest.raises(ValueError, match="timestamped"):
        B.year_from_network(_net(snapshots=pd.RangeIndex(8760)))


def test_two_events_in_a_month_take_the_first_in_registry_order():
    """C3: both certain each month; the first listed wins every month."""
    year = B.year_from_network(_net())
    a = {**HEAT, "frequency_per_year": 365}
    b = {**DARK, "frequency_per_year": 365}
    for order, first in (([a, b], "heatwave"), ([b, a], "dark")):
        s = B.draw_sample(year, order, {}, 0)
        assert {p["stress_id"] for p in s["time_base"] if p["stress_id"]} == {first}


def test_an_event_as_long_as_the_month_stresses_all_of_it():
    """C3: event_days is clamped to the month: February (28 days) at 28
    event days has no plain day; 31-day months keep 3 plain days."""
    always = {**HEAT, "frequency_per_year": 365}
    s = B.draw_sample(B.year_from_network(_net()), [always], {"event_days": 28}, 0)
    feb = [p for p in s["time_base"] if p["month"] == "2030-02"]
    assert [(p["stress_id"], p["weight_days"]) for p in feb] == [("heatwave", 28.0)]
    jan = [p for p in s["time_base"] if p["month"] == "2030-01"]
    assert [(p["stress_id"], p["weight_days"]) for p in jan] == [
        (None, 3.0),
        ("heatwave", 28.0),
    ]
    for p in s["time_base"]:  # the multipliers ride on the stressed day only
        plain = p["stress_id"] is None
        assert (p["load_multiplier"], p["availability_multiplier"]) == (
            (1.0, 1.0) if plain else (1.12, 0.85)
        )


@pytest.mark.parametrize(
    "method,samples,picked",
    [
        ("quantile", 11, [1, 5, 9]),  # ranks floor(q * 10 + 0.5)
        ("quantile", 3, [0, 1, 2]),
        ("quantile", 1, [0, 0, 0]),
        ("sample_average", 10, [0, 3, 7]),  # the first sample of each bin
    ],
)
def test_ties_in_severity_break_by_sample_index(method, samples, picked):
    """C4: a flat year with no events gives every sample the same severity."""
    year = B.year_from_network(_net(np.full(8760, 10.0), np.zeros(8760)))
    bundle = B.build_bundle(year, [], {"method": method, "samples": samples})
    assert [m["sample"] for m in bundle["members"]] == picked
    assert len({m["severity_mwh"] for m in bundle["members"]}) == 1


@pytest.mark.parametrize(
    "bad,named",
    [
        ({"probabilities": [-0.1, 0.6, 0.5]}, "probabilities"),
        ({"probabilities": [float("nan"), 0.5, 0.5]}, "probabilities"),
        ({"probabilities": [float("inf"), 0.5, 0.5]}, "probabilities"),
        ({"quantiles": [0.1, 0.5, 1.0]}, "quantiles"),
        ({"quantiles": [0.1, 0.1, 0.9]}, "quantiles"),
        ({"samples": 0}, "samples"),
        ({"samples": 5001}, "samples"),
        ({"event_days": 29}, "event_days"),
        ({"event_days": 7.5}, "event_days"),
        ({"seed": "1"}, "seed"),
        ({"seed": -1}, "seed"),
        ({"method": None}, "method"),
    ],
)
def test_each_bad_setting_is_refused_by_name(tmp_path, bad, named):
    """C5: one named problem from the sidecar, never a silent default."""
    (tmp_path / ST.SIDECAR_NAME).write_text(
        json.dumps({"__schema__": ST.SCHEMA, "scenarios": [], "bundle": bad})
    )
    with pytest.raises(ST.StressValidationError, match=named):
        ST.load_bundle_config(tmp_path)


def test_the_bundle_block_moves_nothing_else(tmp_path, monkeypatch):
    """C6: the block is read by nothing yet. write_sidecars changes only the
    two data-centre stress sidecars, the scenario routes read the same list,
    and the network input fingerprint is the same with or without it."""
    import routers.adequacy_worksheet as R
    from project_templates import eh_templates as T
    from routers.deps import AuthorizedProject
    from services import workflow_tools
    from services.project_context import ProjectContext

    for tid in T.TEMPLATE_META:
        T.write_sidecars(tmp_path / "with" / tid, tid)
    monkeypatch.setattr(T, "_stress_bundle", lambda tid: {})
    for tid in T.TEMPLATE_META:
        T.write_sidecars(tmp_path / "without" / tid, tid)
    changed = sorted(
        str(f.relative_to(tmp_path / "with"))
        for f in (tmp_path / "with").rglob("*")
        if f.is_file()
        and f.read_bytes()
        != (tmp_path / "without" / f.relative_to(tmp_path / "with")).read_bytes()
    )
    assert changed == [
        f"eh_datacenter/{ST.SIDECAR_NAME}",
        f"eh_datacenter_staged/{ST.SIDECAR_NAME}",
    ]
    assert len(list((tmp_path / "with").rglob("*"))) == len(
        list((tmp_path / "without").rglob("*"))
    )

    prints, served = [], []
    for side in ("with", "without"):
        d = tmp_path / side / "eh_datacenter"
        served.append(
            R.get_stress_scenarios(
                project=AuthorizedProject(
                    name="p", directory=d, uuid="u", org_id="o", registry_key="o/u"
                )
            )
        )
        ctx = ProjectContext(network=T.build_eh_datacenter(), storage_dir=str(d))
        prints.append(workflow_tools._network_input_fingerprint(ctx, exact=True))
    assert served[0] == served[1] and served[0]["error"] is None
    assert prints[0] == prints[1]


@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_a_scenario_round_trip_leaves_the_sidecar_byte_equal(tmp_path, tid):
    """C7: load and save the scenarios of a template's sidecar."""
    src = (TEMPLATES / tid / ST.SIDECAR_NAME).read_bytes()
    (tmp_path / ST.SIDECAR_NAME).write_bytes(src)
    ST.save_scenarios(tmp_path, ST.load_scenarios(tmp_path))
    assert (tmp_path / ST.SIDECAR_NAME).read_bytes() == src


# ── mutant survivors (C8) ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "bad",
    [
        {"seed": [1]},
        {"seed": float("nan")},
        {"seed": float("inf")},
        {"samples": float("nan")},
        {"event_days": float("-inf")},
        {"sample": 100},  # a typo is refused, never a silent default
        {"quantiles": ["a", 0.5, 0.9]},
        {"quantiles": [0.1, 0.5, 0.5]},
        {"members": [{"id": "best", "name": "Best"}, {"id": "worst", "name": "Worst"}]},
        {"members": "best,average,worst"},
        {"members": ["best", {"id": "a", "name": "A"}, {"id": "w", "name": "W"}]},
        {
            "members": [
                {"id": 1, "name": "B"},
                {"id": "a", "name": "A"},
                {"id": "w", "name": "W"},
            ]
        },
        {
            "members": [
                {"id": "b", "name": 1},
                {"id": "a", "name": "A"},
                {"id": "w", "name": "W"},
            ]
        },
        {
            "members": [
                {"id": "b", "name": " "},
                {"id": "a", "name": "A"},
                {"id": "w", "name": "W"},
            ]
        },
        {
            "members": [
                {"id": "b", "name": "x" * 81},
                {"id": "a", "name": "A"},
                {"id": "w", "name": "W"},
            ]
        },
    ],
)
def test_more_bad_settings_are_refused(bad):
    with pytest.raises(ST.StressValidationError):
        B.validate_bundle_config(bad)


def test_an_80_character_member_name_is_accepted():
    members = [
        {"id": "b", "name": "x" * 80},
        {"id": "a", "name": "A"},
        {"id": "w", "name": "W"},
    ]
    assert (
        B.validate_bundle_config({"members": members})["members"][0]["name"] == "x" * 80
    )


def test_year_reads_static_values_solved_sizes_and_electrical_loads_only():
    n = _net(load=np.full(8760, 10.0), pv=np.full(8760, 0.5))
    n.generators.at["pv", "p_nom_opt"] = 30.0  # a solved size wins over p_nom
    n.add(
        "Generator", "wind", bus="el", p_nom=4.0, p_max_pu=0.25
    )  # static availability
    n.add("Load", "base", bus="el", p_set=2.0)  # static load
    n.add("Bus", "heat", carrier="heat")
    n.add("Load", "heat_demand", bus="heat", p_set=pd.Series(50.0, index=YEAR))
    year = B.year_from_network(n)
    assert np.allclose(year.load, 12.0)
    assert np.allclose(year.renew, 30.0 * 0.5 + 4.0 * 0.25)


def test_no_scenarios_and_the_rank_of_a_tie():
    year = B.year_from_network(_net(np.full(8760, 10.0), np.zeros(8760)))
    bundle = B.build_bundle(year, None, {"samples": 5})
    assert bundle["notes"] == []
    assert bundle["clustered_year"]["severity_rank"] == 1.0  # ties count as at or below


def test_the_class_c_sweep_is_byte_identical_with_or_without_the_block(
    tmp_path, monkeypatch
):
    """C6: the sweep's rows from the scenarios of a data-centre sidecar with
    and without the bundle block."""
    import queue

    from services.solver_service import SolverConfig
    from project_templates import eh_templates as T
    from services.pypsa_service import PyPSAService

    T.write_sidecars(tmp_path / "with", "eh_datacenter")
    monkeypatch.setattr(T, "_stress_bundle", lambda tid: {})
    T.write_sidecars(tmp_path / "without", "eh_datacenter")
    out = []
    for side in ("with", "without"):
        n = pypsa.Network()
        n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
        n.add("Bus", "b", carrier="AC")
        n.add("Load", "l", bus="b", p_set=100.0)
        n.add("Generator", "g", bus="b", carrier="gas", p_nom=90.0, marginal_cost=10.0)
        n.add(
            "Generator",
            "pv",
            bus="b",
            p_nom=20.0,
            p_max_pu=pd.Series([0.5, 1.0], index=n.snapshots),
        )
        PyPSAService.set_network(n)
        rows, _ = ST.run_class_c_sweep(
            n,
            PyPSAService.get_lock(),
            SolverConfig(voll=3000.0),
            ST.load_scenarios(tmp_path / side),
            log_queue=queue.SimpleQueue(),
        )
        out.append(json.dumps(rows, sort_keys=True, default=str))
    assert out[0] == out[1] and "heatwave" in out[0]


# ── GK A (44) review ──────────────────────────────────────────────────────


def test_a_declined_extendable_unit_adds_no_renewables():
    """The capacity is copt.solved_capacity: an extendable PV the LP sized to
    0 is 0 MW, never its 50 MW nameplate."""
    n = _net(load=np.full(8760, 10.0), pv=np.full(8760, 0.5))
    n.add(
        "Generator",
        "pv_new",
        bus="el",
        p_nom=50.0,
        p_nom_extendable=True,
        p_max_pu=pd.Series(0.5, index=YEAR),
    )
    n.generators.at["pv_new", "p_nom_opt"] = 0.0
    assert np.allclose(B.year_from_network(n).renew, 15.0 * 0.5)
    n.generators.at["pv_new", "p_nom_opt"] = 8.0  # a built size counts
    assert np.allclose(B.year_from_network(n).renew, 15.0 * 0.5 + 8.0 * 0.5)


def test_interleaved_ties_keep_sample_order():
    """20 samples, severities 0 and 1 alternating: a stable sort lists the
    even samples, then the odd ones. An unstable sort may not."""
    sev = np.array([i % 2 for i in range(20)], dtype=float)
    q = B.validate_bundle_config({"samples": 20})
    assert [s for s, _ in B._pick(sev, q)] == [4, 1, 15]  # ranks 2, 10, 17
    a = B.validate_bundle_config({"samples": 20, "method": "sample_average"})
    assert [s for s, _ in B._pick(sev, a)] == [0, 12, 9]  # bins [0,6) [6,14) [14,20)


def test_quantile_ranks_round_half_up():
    """6 samples: q·5 = 0.5, 2.5, 4.5 round half up to ranks 1, 3, 5
    (Python's round would give 0, 2, 4)."""
    sev = np.array([5.0, 4.0, 3.0, 2.0, 1.0, 0.0])
    cfg = B.validate_bundle_config({"samples": 6})
    assert B._pick(sev, cfg) == [(4, 0.3), (2, 0.4), (0, 0.3)]


def test_a_zero_weight_day_is_refused_by_name():
    n = _net()
    n.snapshot_weightings.loc[YEAR[24 * 40 : 24 * 41], :] = 0.0  # 10 February
    with pytest.raises(ValueError, match="2030-02-10 has zero snapshot weight"):
        B.year_from_network(n)
