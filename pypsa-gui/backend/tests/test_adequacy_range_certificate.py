# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""ASSUMED-RANGE-1: the reference-design certificate with units on an assumed range."""

from __future__ import annotations

import pytest

from services.adequacy import assumed_ranges as A
from services.adequacy import eh_study as S
from services.adequacy import range_certificate as R
from tests.test_energy_hub_mc_certify import _cert, _cert_network, _pack, _run

GOOD = A.End(0.01, 10.0)
BAD = A.End(20.0, 60.0)


@pytest.fixture(autouse=True)
def classes(monkeypatch):
    monkeypatch.setattr(
        A,
        "CLASSES",
        {
            "wide": A.MachineClass("Wide", A.Range(GOOD, BAD), "p. 1", "p. 2"),
            "mild": A.MachineClass(
                "Mild", A.Range(GOOD, A.End(0.02, 10.0)), "p. 1", "p. 2"
            ),
            "poor": A.MachineClass(
                "Poor", A.Range(BAD, A.End(25.0, 60.0)), "p. 1", "p. 2"
            ),
            "open": A.MachineClass("Open", A.Range(GOOD, None), "p. 1"),
        },
    )


def _hub(**by_unit):
    """Two units of which one carries the load, and never fail unless a class is set."""
    n = _cert_network(units=2, unit_mw=100.0, load_mw=100.0)
    n.generators["outage_rate_value"] = [0.0, 0.0, 0.0]
    n.generators["outage_rate_basis"] = "FOR"
    n.generators["mttr_hours"] = 10.0
    n.generators["outage_range"] = ""
    n.links["outage_rate_value"] = 0.0
    n.links["outage_rate_basis"] = "FOR"
    n.links["mttr_hours"] = 10.0
    for name, key in by_unit.items():
        n.generators.loc[name, "outage_rate_value"] = float("nan")
        n.generators.loc[name, "outage_range"] = key
    return n


def _certificate(n, *, target=0.05, **kw):
    report = _run(n, _pack(target=target), **kw)
    section = _cert(report)
    assert section.status == "ok", (
        section.reason if hasattr(section, "reason") else section
    )
    return section.payload


def test_without_a_range_the_certificate_runs_once_and_says_nothing_of_ranges(
    monkeypatch,
):
    calls = []
    once = S._stage_mc_certify
    monkeypatch.setattr(S, "_stage_mc_certify", lambda st: (calls.append(1), once(st)))
    payload = _certificate(_hub())
    assert len(calls) == 1 and "assumed_ranges" not in payload


def test_reached_at_the_bad_ends_names_the_assumption():
    payload = _certificate(_hub(local0="mild"), target=50.0)
    assert payload["verdict"] == "pass"
    said = payload["assumed_ranges"]
    assert [u["name"] for u in said["units"]] == ["local0"]
    assert said["units"][0]["good"]["source"] == "p. 1"
    assert said["cause"] is None and said["deciding"] == []


def test_a_pair_that_decides_only_together_is_named_together():
    """Either unit carries the load alone, so only both bad ends miss the goal."""
    payload = _certificate(_hub(local0="wide", local1="wide"), target=20.0)
    assert payload["verdict"] == "inconclusive" and payload["confident"] is False
    said = payload["assumed_ranges"]
    assert (
        said["good_case"]["lole_h_per_year"]
        < 20.0
        < said["bad_case"]["lole_h_per_year"]
    )
    assert said["cause"] in ("units", "several")


def test_one_unit_that_decides_is_named():
    n = _hub(local0="wide")
    n.remove("Generator", "local1")
    payload = _certificate(n, target=20.0)
    assert payload["verdict"] == "inconclusive"
    assert payload["assumed_ranges"]["cause"] == "units"
    assert payload["assumed_ranges"]["deciding"] == [["local0"]]


def test_missed_at_the_good_ends_is_a_fail():
    n = _hub(local0="poor")
    n.remove("Generator", "local1")
    payload = _certificate(n, target=20.0)
    assert payload["verdict"] == "fail" and payload["assumed_ranges"]["cause"] is None


def test_a_class_without_a_bad_end_is_never_reached():
    payload = _certificate(_hub(local0="open"), target=50.0)
    assert payload["verdict"] == "inconclusive"
    assert payload["assumed_ranges"]["cause"] == "no_bad_end"
    assert payload["assumed_ranges"]["deciding"] == [["local0"]]


def test_the_plan_and_the_users_network_keep_their_values():
    n = _hub(local0="wide")
    before = n.generators.copy()
    _certificate(n, target=20.0)
    assert before.equals(n.generators[before.columns])


def test_a_range_on_the_import_link_counts_as_data():
    n = _cert_network()
    n.links["outage_range"] = "mild"
    section = _cert(_run(n, _pack("strong_grid", target=100.0)))
    assert "import" in [u["name"] for u in section.payload["assumed_ranges"]["units"]]


def test_a_ranged_unit_outside_the_simulated_plan_changes_nothing():
    """`remote` stands behind the closed import: it is no part of the certificate."""
    assert "assumed_ranges" not in _certificate(_hub(remote="wide"), target=50.0)


def test_a_range_that_cannot_be_read_is_refused_not_taken_as_never_failing():
    n = _hub()
    n.generators.loc["local0", "outage_rate_value"] = float("nan")
    n.generators.loc["local0", "outage_range"] = "no such class"
    section = _cert(_run(n, _pack(target=50.0)))
    assert section.status == "not_established"
    assert "local0" in str(section)


def test_no_unit_is_named_when_not_every_turn_could_be_run(monkeypatch):
    monkeypatch.setattr(R, "MAX_TURNED", 0)
    n = _hub(local0="wide")
    n.remove("Generator", "local1")
    said = _certificate(n, target=20.0)["assumed_ranges"]
    assert said["cause"] == "not_looked" and said["deciding"] == []


def _without_data(n, name="Solar 1"):
    n.add("Generator", name, bus="hub", carrier="my source", p_nom=1.0)
    return n


def test_a_goal_that_supply_without_failure_data_helps_to_reach_is_not_decided():
    n = _hub()
    n.generators["outage_rate_value"] = 0.0
    assert _certificate(n, target=50.0)["verdict"] == "pass"
    report = _run(_without_data(n), _pack(target=50.0))
    payload = _cert(report).payload
    assert payload["verdict"] == "inconclusive" and payload["confident"] is False
    assert payload["no_failure_data"]["holds"] is True
    assert payload["no_failure_data"]["names"] == ["Solar 1"]
    assert report.certified is False


def test_missing_data_leaves_a_missed_goal_missed():
    """Counted as never failing it only helps, so a miss stays a miss."""
    n = _hub(local0="poor")
    n.remove("Generator", "local1")
    payload = _certificate(_without_data(n), target=20.0)
    assert payload["verdict"] == "fail"
    assert "holds" not in payload["no_failure_data"]


def test_missing_data_withdraws_reached_even_in_the_bad_case():
    payload = _certificate(_without_data(_hub(local0="mild")), target=50.0)
    assert payload["verdict"] == "inconclusive"
    said = payload["assumed_ranges"]
    assert said["text"] is None
    assert "in the good case" in said["figure"] and "in the bad case" in said["figure"]
    assert "This rests on assumed failure data for “local0”." in said["notes"]


def test_the_reliability_check_follows_the_same_rule():
    goal = {"verdict": "pass", "confident": True, "target_lole_h": 3.0}
    missing = {"names": ["s"], "text": "x"}
    held, _said, why = R.hold_check(goal, None, missing)
    assert (held["verdict"], held["confident"], why["holds"]) == (
        "not_confident",
        False,
        True,
    )
    assert R.hold_check(goal, None, None) == (goal, None, None)
    miss = {**goal, "verdict": "miss"}
    assert R.hold_check(miss, None, missing) == (miss, None, missing)


@pytest.mark.parametrize("name, target", [("wide", 20.0), ("mild", 50.0)])
def test_the_hours_a_year_of_both_cases_are_those_of_their_own_runs(name, target):
    """The study is one week long, so hours a year and hours of the horizon differ 52 times."""
    n = _hub(local0=name)
    n.remove("Generator", "local1")
    payload = _certificate(n, target=target)
    said = payload["assumed_ranges"]
    assert said["bad_case"]["lole_h_per_year"] == pytest.approx(payload["mc_lole_h"])
    lo, hi = said["bad_case"]["lole_ci_h_per_year"]
    assert lo <= said["bad_case"]["lole_h_per_year"] <= hi
    lo, hi = said["good_case"]["lole_ci_h_per_year"]
    assert lo <= said["good_case"]["lole_h_per_year"] <= hi


@pytest.mark.parametrize("small, large", [("local0", "local1"), ("local1", "local0")])
def test_a_unit_that_differs_only_in_its_output_over_time_is_not_alike(small, large):
    n = _hub(local0="wide", local1="wide")
    n.generators_t.p_max_pu[small] = 0.01
    payload = _certificate(n, target=20.0)
    assert payload["assumed_ranges"]["cause"] == "units"
    assert payload["assumed_ranges"]["deciding"] == [[large]]


def test_alike_is_what_the_simulation_cannot_tell_apart():
    from services.adequacy.link_supply import sampled_fleet

    n = _hub(local0="wide", local1="wide")
    for name, hours, bus in (
        ("b1", 1.0, "hub"),
        ("b2", 1.0, "hub"),
        ("b3", 100.0, "hub"),
    ):
        n.add("StorageUnit", name, bus=bus, carrier="AC", p_nom=10.0, max_hours=hours)
    n.storage_units["outage_range"] = "wide"
    _units, alike = R.fleet_ranges(n, sampled_fleet(n))
    assert alike["generators", "local0"] == alike["generators", "local1"]
    assert alike["storage_units", "b1"] == alike["storage_units", "b2"]
    assert alike["storage_units", "b1"] != alike["storage_units", "b3"]
