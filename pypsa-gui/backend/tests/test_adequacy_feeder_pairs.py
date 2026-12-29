# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The length of a buried cable, and two feeders that may fail together (GK A2, 25 December 2026)."""

import pytest
from services.adequacy import assumed_ranges as A
from services.adequacy import feeder_pairs as fp
from services.adequacy import loop_feeders as lf
from services.adequacy.occurrence import resolve_outage_params

from tests.test_adequacy_loop_feeders import _drawn, _hub
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
)

A_AND_B = ("crit_feeder", "crit_feeder_2")


# ── The length ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("km", "good", "bad"),
    [
        # Per km 95.5/49.4 and 168/33.4 h a year; two terminations at 25/3300 and 451/1130 h, once.
        (1.0, 95.5 / 49.4 + 50 / 3300, 168 / 33.4 + 902 / 1130),
        (3.0, 3 * 95.5 / 49.4 + 50 / 3300, 3 * 168 / 33.4 + 902 / 1130),
        # Not stated: 1 km in the good case, half a percent of the year in the bad one.
        (None, 95.5 / 49.4 + 50 / 3300, 43.8),
        ("", 95.5 / 49.4 + 50 / 3300, 43.8),
    ],
)
def test_the_length_sets_both_cases(km, good, bad):
    r = A.range_of({A.CLASS_COL: "buried_cable", A.LENGTH_COL: km})
    assert r.good.out * 8760 == pytest.approx(good, rel=1e-6)
    assert r.bad.out * 8760 == pytest.approx(bad, rel=1e-6)
    assert round(good, 2) in (1.95, 5.81) and round(bad, 1) in (5.8, 15.9, 43.8)


@pytest.mark.parametrize("km", [0.0, -1.0, float("inf")])
def test_a_length_that_is_none_is_refused(km):
    with pytest.raises(A.AssumedRangeError, match="length of the cable"):
        A.range_of({A.CLASS_COL: "buried_cable", A.LENGTH_COL: km})


def test_the_wire_follows_the_length():
    rows = {r["key"]: r for r in A.class_rows(cable_length_km=3.0)}
    assert rows["buried_cable"]["asks_cable_length"]
    assert not rows["grid_connection"]["asks_cable_length"]
    bad = rows["buried_cable"]["bad"]
    assert bad["failures_per_year"] * bad["repair_hours"] == pytest.approx(15.888, abs=1e-3)  # fmt: skip
    # Under the bad case stands only what it rests on.
    assert "IEEE" in bad["source"] and "43.8" not in bad["source"]
    none = {r["key"]: r for r in A.class_rows()}["buried_cable"]["bad"]
    assert none["source"] == "No length stated: 43.8 h a year, an assumption without a source"  # fmt: skip


# ── Two feeders ─────────────────────────────────────────────────────────────


def _two(said=("", ""), *, rate=0.01, hub=_hub_with_one_critical_feeder):
    """Two feeders, each out 1 % of the time: both at once 0.876 h a year, one alone 87.6 h."""
    n = hub(feeder_rate=rate)
    row = n.links.loc["crit_feeder"]
    n.add("Link", "crit_feeder_2", bus0="island", bus1="crit", p_nom=20.0, efficiency=1.0, carrier="AC")  # fmt: skip
    for col in ("outage_rate_value", "mttr_hours", "eh_role"):
        n.links.at["crit_feeder_2", col] = row[col]
    n.links[fp.SHARED_COL] = ""
    n.links.loc[list(A_AND_B), fp.SHARED_COL] = list(said)
    return n


ROWS = [
    {
        "name": f,
        "model": "composed",
        "pocket_buses": ["crit"],
        "feeders": list(A_AND_B),
    }
    for f in A_AND_B
]


@pytest.mark.parametrize(
    ("said", "doubt"),
    [
        (("", ""), {A_AND_B: ""}),
        (("no", ""), {}),  # one answer speaks for both
        (("no", "no"), {}),
        (("yes", ""), {A_AND_B: "yes"}),
        (("no", "yes"), {A_AND_B: "yes"}),
    ],
)
def test_which_feeders_may_fail_together(said, doubt):
    n = _two(said)
    assert fp.in_doubt(n, ROWS) == doubt
    assert fp.in_doubt(n, ROWS[:1]) == {}


def test_of_three_feeders_two_have_to_be_stated():
    n = _two(("no", ""))
    n.add("Link", "third", bus0="island", bus1="crit", p_nom=20.0)
    n.links.at["third", fp.SHARED_COL] = ""
    rows = [{**r, "feeders": [*A_AND_B, "third"]} for r in (*ROWS, {**ROWS[0], "name": "third"})]  # fmt: skip
    assert list(fp.in_doubt(n, rows).values()) == [""]
    n.links.at["third", fp.SHARED_COL] = "no"
    assert fp.in_doubt(n, rows) == {}


def test_a_feeder_that_carries_nothing_is_no_second_one():
    rows = [ROWS[0], {**ROWS[1], "model": "no_capacity"}]
    assert fp.groups(rows) == fp.groups([ROWS[0], {**ROWS[1], "dead": True}]) == []


def test_as_one_they_are_the_worst_with_the_size_of_both():
    n = _two()
    n.links.at["crit_feeder_2", "outage_rate_value"] = 0.02
    one = fp.as_one(n, {A_AND_B: ""})
    assert "crit_feeder" not in one.links.index
    assert one.links.at["crit_feeder_2", "p_nom"] == 40.0
    assert list(n.links.loc[list(A_AND_B), "p_nom"]) == [20.0, 20.0]


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_as_one_they_have_the_worst_share_and_the_longest_repair(order):
    """With 8 h of battery behind the bus and exponential repairs, 1 % of 4 h is 87.6 x e^(-8/4) = 11.9 h a year short,
    0.9 % of 100 h is 78.8 x e^(-0.08) = 72.8. As one: 87.6 x e^(-0.08) = 80.9, no better than either."""
    n = _two()
    pair = [((0.01, 4.0), (0.009, 100.0))[i] for i in order]
    n.links.loc[list(A_AND_B), ["outage_rate_value", "mttr_hours"]] = pair
    one = fp.as_one(n, {A_AND_B: ""})
    (left,) = [x for x in A_AND_B if x in one.links.index]
    assert left == A_AND_B[order.index(0)]
    assert tuple(one.links.loc[left, ["outage_rate_value", "mttr_hours"]]) == (0.01, 100.0)  # fmt: skip
    # A feeder that never fails adds no repair time.
    n.links.at[A_AND_B[order.index(1)], "outage_rate_value"] = 0.0
    assert fp.as_one(n, {A_AND_B: ""}).links.at[left, "mttr_hours"] == 4.0


@pytest.mark.parametrize("order", [(1.0, 10.0), (10.0, 1.0)])
def test_as_one_two_cables_take_the_longer_ones_share_and_the_shorter_ones_repair(
    order,
):
    """Bad cases: 1 km 5.83 h a year, 183.8 h each; 10 km 51.10 h a year (10 x 168/33.4 + 0.798), 169.7 h each."""
    n = _two()
    n.links.loc[list(A_AND_B), ["outage_rate_value", "mttr_hours"]] = float("nan")
    n.links[A.CLASS_COL], n.links[A.LENGTH_COL] = "", float("nan")
    n.links.loc[list(A_AND_B), A.CLASS_COL] = "buried_cable"
    n.links.loc[list(A_AND_B), A.LENGTH_COL] = list(order)
    one = fp.as_one(n, {A_AND_B: ""})
    (left,) = [x for x in A_AND_B if x in one.links.index]
    assert left == A_AND_B[order.index(10.0)]
    params = resolve_outage_params(one, "links").loc[left]
    assert params["rate"] * 8760 == pytest.approx(51.10, abs=0.01)
    assert params["mttr_hours"] == pytest.approx(183.8, abs=0.05)


def test_as_one_a_feeder_without_failure_data_stays_without():
    n = _two()
    n.links.at["crit_feeder_2", "outage_rate_value"] = float("nan")
    one = fp.as_one(n, {A_AND_B: ""})
    assert resolve_outage_params(one, "links").at["crit_feeder_2", "source"] == "missing"  # fmt: skip


@pytest.mark.parametrize(
    ("said", "goal_h", "verdict"),
    [
        # Independent 0.876 h a year, as one 87.6 h.
        (("", ""), 3.0, "inconclusive"),
        (("yes", ""), 3.0, "inconclusive"),
        (("no", ""), 3.0, "pass"),
        (("", ""), 100.0, "pass"),  # reached even if they always fail together
        (("yes", "yes"), 100.0, "pass"),
        (("", ""), 0.5, "fail"),  # a clear miss stays a miss
        (("no", "no"), 0.5, "fail"),
    ],
)
def test_the_study_decides_only_what_the_answer_allows(said, goal_h, verdict):
    pay = _run(_two(said), _pack(goal_h)).sections["certification"].payload
    assert pay["verdict"] == verdict
    why = pay.get("no_failure_data") or {}
    assert (why.get("cause") == fp.KEY) is (verdict == "inconclusive")
    entered = "share no trench and no board" in (pay["critical_feeder_note"] or "")
    assert entered is (said[0] == "no")
    if verdict != "inconclusive":
        return
    assert why["names"] == list(A_AND_B) and why["holds"]
    assert why["apart_h_per_year"] == pytest.approx(0.876, abs=1e-3)
    assert why["together_h_per_year"] == pytest.approx(87.6, abs=0.1)
    text = why["text"]
    both = "“crit_feeder” and “crit_feeder_2”"
    if said[0] == "yes":
        assert text == (
            f"Not decided: {both} share a trench or a board, so one fault can cut both, and the app can't count that "
            "yet. Plan separate routes and boards, or more supply at the loads."
        )
    else:
        assert text.startswith(f"Not decided: the goal is reached only if {both} don't fail together, and that is not stated.")  # fmt: skip
        assert text.endswith("Say whether they share a trench or a board.")


def test_a_stopped_second_run_says_that_it_gave_no_figure():
    text = fp.held({A_AND_B: ""}, 0.9, None)["text"]
    assert "could not be calculated" in text


# ── One answer for both, in Properties ──


def _put(client, name, **change):
    row = client.get("/api/network/links").json()
    [link] = [x for x in row if x["name"] == name]
    r = client.put(f"/api/network/links/{name}", json={**link, **change})
    assert r.status_code == 200, r.text


def test_the_answer_at_one_cable_counts_for_both(client):
    from services.pypsa_service import PyPSAService

    PyPSAService.set_network(_two())
    unit = "/api/network/asset_schema/Link/units/"
    assert client.get(unit + "crit_feeder").json()["feeders_with"] == ["crit_feeder_2"]
    assert client.get(unit + "import_poc").json()["feeders_with"] == []

    def said():
        rows = {x["name"]: x for x in client.get("/api/network/links").json()}
        return [rows[f]["shares_feeder_route"] for f in A_AND_B]

    _put(client, "crit_feeder_2", shares_feeder_route="no")
    assert said() == ["no", "no"]
    _put(client, "crit_feeder", shares_feeder_route="yes")
    assert said() == ["yes", "yes"]
    _put(client, "crit_feeder", shares_feeder_route=None)
    assert said() == [None, None]


# ── The sizing loops ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("said", "goal_h", "verdict"),
    [("", 3.0, "not_confident"), ("no", 3.0, "pass"), ("", 100.0, "pass")],
)
def test_a_plan_of_a_loop_follows_the_same_rule(said, goal_h, verdict):
    plan = lf.snapshot(_two((said, ""), hub=_hub))
    goal = _drawn(plan, goal_h)["goal"]
    assert goal["verdict"] == verdict
    assert ("feeders_together" in goal) is (verdict == "not_confident")


def test_a_loop_is_refused_where_no_plan_can_settle_it():
    n = _two(hub=_hub)
    text = lf.feeders_alone(n, lf.snapshot(n), 3.0, 1.0)
    assert text.startswith(
        "No plan can be shown to reach the goal of at most 3 h a year. Not decided: the goal is reached only if “crit_feeder” and"
    )
    assert text.endswith("Say whether they share a trench or a board.")
    n = _two(("no", ""), hub=_hub)
    assert lf.feeders_alone(n, lf.snapshot(n), 3.0, 1.0) is None


# ── The site a user enters ──────────────────────────────────────────────────


def test_an_entered_site_states_neither_the_length_nor_the_route():
    from services.flow_service import _run_default_items
    from project_templates import eh_site as S
    from services.adequacy.run_assumptions import cable_length_rows, feeder_pair_rows

    n = S.build_eh_site(S.site_params({}))
    feeders = list(S.CRITICAL_FEEDERS)
    assert list(n.links.loc[feeders, A.CLASS_COL]) == ["buried_cable"] * 2
    rows = cable_length_rows(n)
    assert [r["entity"] for r in rows] == feeders
    assert {r["shown"] for r in rows} == {"not stated"}
    [pair] = feeder_pair_rows(n)
    assert (pair["label"], pair["shown"]) == (
        "Whether “critical_feeder” and “critical_feeder_2” can fail together",
        "not stated",
    )
    assert rows[0]["reason"] == "the good case assumes 1 km, the bad case 44 hours out of service a year"  # fmt: skip
    [item] = _run_default_items(
        [pair], None
    )  # an open question, not an assumption to confirm
    assert item["message"] == (
        "Whether “critical_feeder” and “critical_feeder_2” can fail together: not stated. A goal that is reached only "
        "because they fail independently stays undecided. Answer it at either of them."
    )
    n.links.loc[feeders, A.LENGTH_COL] = 0.4
    assert cable_length_rows(n) == []


def test_a_templates_assumed_length_is_listed_until_someone_changes_it():
    from project_templates import eh_templates as T
    from services.adequacy.run_assumptions import cable_length_rows
    from services.asset_schema import provenance

    n = T.BUILDERS["eh_microgrid"]()
    [row] = cable_length_rows(n)
    assert (row["entity"], row["shown"]) == ("hospital_feeder", "1 km")
    provenance.mark_customised(n, "Link", "hospital_feeder", [A.LENGTH_COL])
    assert cable_length_rows(n) == []
