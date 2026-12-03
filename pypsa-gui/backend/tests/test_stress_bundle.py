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
    other = B.build_bundle(year, [HEAT, DARK], {"seed": 1})
    assert [m["time_base"] for m in other["members"]] != [
        m["time_base"] for m in bundle["members"]
    ]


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
        {"samples": 2},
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
    assert raw["bundle"] == B.DEFAULT_BUNDLE
    assert ST.load_bundle_config(TEMPLATES / tid) == B.DEFAULT_BUNDLE


def test_only_the_datacenter_templates_write_a_bundle(tmp_path):
    from project_templates import eh_templates as T

    T.write_sidecars(tmp_path / "dc", "eh_datacenter")
    T.write_sidecars(tmp_path / "mg", "eh_microgrid")
    assert (
        json.loads((tmp_path / "dc" / ST.SIDECAR_NAME).read_text())["bundle"]
        == B.DEFAULT_BUNDLE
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
    assert ST.load_bundle_config(tmp_path) == B.DEFAULT_BUNDLE  # no sidecar: defaults
    ST.save_scenarios(tmp_path, [HEAT])
    assert "bundle" not in json.loads((tmp_path / ST.SIDECAR_NAME).read_text())
    assert ST.load_bundle_config(tmp_path) == B.DEFAULT_BUNDLE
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
