"""
E4-06: a must-stay-on bus is short whenever the feeders that are left carry
less than its load, not only when every feeder is out. Each expected figure is
an enumeration of the feeder states by hand (see the comments).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from services.adequacy import critical_feeders as cf
from services.adequacy import mc
from services.adequacy.copt import CoptUnit
from services.adequacy.mc import MCInputs, PocketSpec, StorageSpec, simulate
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
)


def _second(n, name="crit_feeder_2", **kw):
    rate = kw.pop("rate", 0.01)
    kw = {
        "bus0": "island",
        "bus1": "crit",
        "p_nom": 20.0,
        "efficiency": 1.0,
        "carrier": "AC",
        **kw,
    }
    n.add("Link", name, **kw)
    n.links.at[name, "eh_role"] = ""
    n.links.at[name, "outage_rate_value"] = rate
    n.links.at[name, "mttr_hours"] = 8.0
    # These tests are about sizes: what a shared trench does is in test_adequacy_feeder_pairs.
    n.links["shares_feeder_route"] = "no"
    return n


def _rows(n):
    return cf.critical_feeders(
        n, hub_buses=["island", "crit"], import_links=["import_poc"]
    )


def _terms(n):
    rows, mw = _rows(n)
    pockets = cf.pocket_series(n, rows, feeder_mw=mw)
    w = n.snapshot_weightings.generators.to_numpy(float)
    return cf.pocket_terms(pockets, w)


# ── the table of the finding, through the study's own certification ─────


@pytest.mark.parametrize(
    "size, second, hours, energy, verdict",
    [
        # 0.01² × 8,760 h, 10 MW missing.
        (20.0, {}, 0.876, 8.76, "pass"),
        # One of two out: 2 × 0.01 × 0.99 × 8,760 h at 4 MW, both: 0.876 h at 10 MW.
        (6.0, {"p_nom": 6.0}, 174.324, 702.552, "fail"),
        # The solve leaves the candidate at 0 MW: 0.01 × 8,760 h.
        (
            20.0,
            {
                "p_nom": 0.0,
                "p_nom_extendable": True,
                "p_nom_max": 50.0,
                "capital_cost": 1e3,
            },
            87.6,
            876.0,
            "fail",
        ),
        (20.0, {"active": False}, 87.6, 876.0, "fail"),
    ],
)
def test_the_certified_hours_follow_the_feeders_sizes(
    size, second, hours, energy, verdict
):
    n = _second(_hub_with_one_critical_feeder(), **second)
    n.links.at["crit_feeder", "p_nom"] = size
    report = _run(n, _pack())
    sec = report.sections["certification"]
    assert report.mc_lole_h == pytest.approx(hours, rel=1e-6)
    assert sec.payload["eue_mwh"] == pytest.approx(energy, rel=1e-6)
    assert sec.payload["verdict"] == verdict, sec.note


def test_a_feeder_without_capacity_is_named():
    n = _second(_hub_with_one_critical_feeder(), active=False)
    rows, _ = _rows(n)
    assert {r["name"]: r["model"] for r in rows} == {
        "crit_feeder": "composed",
        "crit_feeder_2": "no_capacity",
    }
    note = cf.certification_note(rows)
    assert "“crit_feeder_2” has no capacity (0 MW)" in note


@pytest.mark.parametrize(
    "sizes, starts",
    [
        # Load 10 MW: 6 + 6 carry it, one alone does not; 4 + 4 never do.
        ((6.0, 6.0), "With a feeder out, “crit_feeder” and “crit_feeder_2”"),
        ((4.0, 4.0), "Even with all feeders in service, “crit_feeder” and “crit_"),
        ((4.0, None), "“crit_feeder”"),
        ((10.0, 10.0), None),
    ],
)
def test_the_note_says_when_the_feeders_are_too_small(sizes, starts):
    n = _hub_with_one_critical_feeder()
    if sizes[1] is not None:
        n = _second(n, p_nom=sizes[1])
    n.links.at["crit_feeder", "p_nom"] = sizes[0]
    note = _run(n, _pack()).sections["certification"].payload["critical_feeder_note"]
    if starts is None:
        assert "carry less than" not in note
        return
    assert f". {starts}" in note
    assert (
        " can carry less than the load of “crit”. Those hours count as shortfall, "
        "by the missing part" in note
    )


def test_names_in_the_note_stop_at_five():
    rows = [
        {
            "name": f"f{i}",
            "model": "no_capacity",
            "buses": ["crit"],
            "pocket_buses": ["crit"],
        }
        for i in range(7)
    ]
    note = cf.certification_note(rows)
    assert "“f0”, “f1”, “f2”, “f3”, “f4” and 2 more have no capacity (0 MW)" in note
    assert "“f0”, “f1” and “f2” have no" in cf.certification_note(rows[:3])


def test_a_bus_whose_only_feeder_has_no_capacity_is_short_every_hour():
    n = _hub_with_one_critical_feeder()
    n.links.at["crit_feeder", "p_nom"] = 0.0
    assert _terms(n) == pytest.approx((8760.0, 87600.0))


def test_a_feeder_without_capacity_needs_no_outage_data():
    # It feeds nothing, so its unread rate must not bound the pocket.
    n = _second(_hub_with_one_critical_feeder(), p_nom=0.0, rate=float("nan"))
    rows, _ = _rows(n)
    assert {r["name"]: r["model"] for r in rows}["crit_feeder"] == "composed"
    assert _terms(n) == pytest.approx((87.6, 876.0))


def _own_unit(n, mw=1.0, rate=1e-9):
    n.add(
        "Generator",
        "own",
        bus="crit",
        carrier="gas",
        p_nom=mw,
        marginal_cost=9.0,
        outage_rate_value=rate,
        outage_rate_basis="EFORd",
        mttr_hours=8.0,
    )
    return n


def test_a_feeder_without_capacity_does_not_stop_the_simulation_of_its_bus():
    # Own unit 1 MW: 9 MW short while the good feeder is out, 10 %. The 0 MW feeder has no outage data and needs none.
    n = _own_unit(_hub_with_one_critical_feeder(feeder_rate=0.1))
    _second(n, "a_first", active=False, rate=float("nan"))
    report = _run(n, _pack())
    pay = report.sections["certification"].payload
    assert {r["name"]: r["model"] for r in pay["critical_feeders"]} == {
        "crit_feeder": "sampled",
        "a_first": "no_capacity",
    }
    assert report.mc_lole_h == pytest.approx(876.0, rel=0.15)
    assert pay["eue_mwh"] == pytest.approx(9 * report.mc_lole_h)


def test_a_bus_whose_feeders_all_have_no_capacity_lives_on_its_own_unit():
    n = _own_unit(_hub_with_one_critical_feeder(), mw=12.0, rate=0.1)
    n.links["active"] = n.links.index != "crit_feeder"
    report = _run(n, _pack())
    assert report.mc_lole_h == pytest.approx(876.0, rel=0.15)
    pay = report.sections["certification"].payload
    assert pay["eue_mwh"] == pytest.approx(10 * report.mc_lole_h)


@pytest.mark.parametrize(
    "own, p_min, said",
    [
        # Load 10 MW. A one-way feeder takes nothing back.
        (9.0, 0.0, False),
        (12.0, 0.0, True),
        # 20 MW × 0.5 can go back: 10 + 10.
        (12.0, -0.5, False),
        (25.0, -0.5, True),
    ],
)
def test_the_note_names_a_bus_that_can_send_more_than_its_feeders_take(
    own, p_min, said
):
    n = _own_unit(_hub_with_one_critical_feeder(), mw=own)
    n.links.at["crit_feeder", "p_min_pu"] = p_min
    note = _run(n, _pack()).sections["certification"].payload["critical_feeder_note"]
    assert ("The units and batteries of “crit” can give more than" in note) is said


def test_a_feeder_laid_from_the_bus_takes_back_what_it_carries_forwards():
    # From crit to the hub, 20 MW in reverse and nothing forwards: one way.
    n = _own_unit(_hub_with_one_critical_feeder(), mw=12.0)
    n.links.at["crit_feeder", "p_min_pu"] = -1.0
    _second(n, bus0="crit", bus1="island", p_min_pu=-1.0, p_max_pu=0.0)
    n.links["active"] = n.links.index != "crit_feeder"
    note = _run(n, _pack()).sections["certification"].payload["critical_feeder_note"]
    assert "The units and batteries of “crit” can give more than" in note


def test_a_battery_counts_in_what_a_bus_can_send_back():
    n = _hub_with_one_critical_feeder()
    n.add(
        "StorageUnit",
        "bat",
        bus="crit",
        carrier="battery",
        p_nom=15.0,
        max_hours=4.0,
    )
    note = _run(n, _pack()).sections["certification"].payload["critical_feeder_note"]
    assert "The units and batteries of “crit” can give more than" in note


def test_the_part_that_is_missing_counts_even_with_every_feeder_in():
    n = _hub_with_one_critical_feeder()
    n.links.at["crit_feeder", "p_nom"] = 7.0
    # 3 MW short 99 % of the time, 10 MW the rest.
    assert _terms(n) == pytest.approx((8760.0, 8760.0 * (0.99 * 3 + 0.01 * 10)))


def test_efficiency_and_hourly_availability_reduce_a_feeder():
    n = _hub_with_one_critical_feeder()
    n.links.at["crit_feeder", "efficiency"] = 0.5  # 20 MW in, 10 MW out: enough
    assert _terms(n)[0] == pytest.approx(87.6)
    n.links_t.p_max_pu["crit_feeder"] = np.where(np.arange(168) < 84, 1.0, 0.4)
    # Half the hours at 20 x 0.4 x 0.5 = 4 MW: 6 MW short there, all 10 MW in
    # 1 % of the hours.
    assert _terms(n) == pytest.approx(
        (4380.0 * 1.01, 4380.0 * (0.99 * 6 + 0.01 * 10) + 43.8 * 10)
    )


def test_a_feeder_run_backwards_carries_its_reverse_limit():
    n = _hub_with_one_critical_feeder()
    n.links.at["crit_feeder", "p_nom"] = 0.0
    _second(n, "back", bus0="crit", bus1="island", p_min_pu=-0.4, efficiency=0.5)
    # 20 MW × 0.4 = 8 MW arrive at bus0 (the efficiency is lost at the far end).
    assert _terms(n)[1] == pytest.approx(8760.0 * (0.99 * 2 + 0.01 * 10))


def test_a_one_way_link_away_from_the_bus_is_no_feeder():
    n = _hub_with_one_critical_feeder()
    _second(n, "away", bus0="crit", bus1="island", p_nom=0.0)
    assert [r["name"] for r in _rows(n)[0]] == ["crit_feeder"]


def test_an_unsolved_candidates_size_is_not_known_and_keeps_todays_figure():
    n = _second(_hub_with_one_critical_feeder(), p_nom=0.0, p_nom_extendable=True)
    assert _terms(n)[0] == pytest.approx(0.876)


def test_an_unsolved_candidate_that_is_out_for_hours_carries_nothing_then():
    """Its size is not known (no limit), and no limit times 0 is still 0 MW."""
    n = _second(_hub_with_one_critical_feeder(), p_nom_extendable=True, p_nom=0.0)
    n.links_t.p_max_pu["crit_feeder_2"] = np.where(np.arange(168) < 84, 1.0, 0.0)
    assert _terms(n)[0] == pytest.approx(4380.0 * (0.01 + 1e-4))


def _staged(n):
    """The hub on two periods, 84 hours each."""
    m = n.copy()
    hours = pd.date_range("2030-01-01", periods=84, freq="h")
    m.set_snapshots(
        pd.MultiIndex.from_product([[2030, 2035], hours], names=["period", "timestep"])
    )
    m.investment_periods = [2030, 2035]
    m.snapshot_weightings.loc[:, :] = 1.0
    return m


def test_a_feeder_built_later_carries_only_from_its_year():
    n = _staged(_second(_hub_with_one_critical_feeder()))
    n.links.at["crit_feeder_2", "build_year"] = 2035
    n.links.at["crit_feeder_2", "lifetime"] = 40.0
    rows, mw = _rows(n)
    [p] = cf.pocket_series(n, rows, feeder_mw=mw)
    w = np.ones(168)
    assert cf.pocket_terms([p], w, slice(0, 84))[0] == pytest.approx(0.84)
    assert cf.pocket_terms([p], w, slice(84, 168))[0] == pytest.approx(84e-4)


def test_supply_behind_a_feeder_is_judged_in_each_period():
    # The second feeder comes from a bus of its own whose unit is built in 2035.
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "far", carrier="AC")
    n.add("Generator", "late", bus="far", carrier="gas", p_nom=50.0)
    _second(n, bus0="far")
    n = _staged(n)
    n.generators.at["late", "build_year"] = 2035
    n.generators.at["late", "lifetime"] = 40.0
    rows, mw = cf.critical_feeders(
        n, hub_buses=["island", "crit", "far"], import_links=["import_poc"]
    )
    [p] = cf.pocket_series(n, rows, feeder_mw=mw)
    w = np.ones(168)
    assert cf.pocket_terms([p], w, slice(0, 84))[0] == pytest.approx(0.84)
    assert cf.pocket_terms([p], w, slice(84, 168))[0] == pytest.approx(84e-4)


@pytest.mark.parametrize("built, chained", [(2030, False), (2035, True)])
def test_a_feeder_is_chained_in_the_years_before_its_bus_has_a_unit(built, chained):
    """Until its unit comes, ``mid`` lives on ``up``, which can fail too: 5.0 h in 2030, not 0.84 h."""
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "mid", carrier="AC")
    n.add("Generator", "late", bus="mid", carrier="gas", p_nom=50.0)
    n.links.at["crit_feeder", "bus0"] = "mid"
    _second(n, "up", bus0="island", bus1="mid", rate=0.05)
    n = _staged(n)
    n.generators.at["late", "build_year"] = built
    n.generators.at["late", "lifetime"] = 40.0
    rows, _ = cf.critical_feeders(
        n, hub_buses=["island", "crit", "mid"], import_links=["import_poc"]
    )
    assert [(r["name"], r["chained"]) for r in rows] == [("crit_feeder", chained)]


def test_a_feeder_supplies_nothing_until_the_link_before_it_is_built():
    # ``mid`` gets its unit and the Link that reaches it in 2035.
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "mid", carrier="AC")
    n.add("Generator", "late", bus="mid", carrier="gas", p_nom=50.0)
    _second(n, bus0="mid")
    _second(n, "up", bus1="mid")
    n = _staged(n)
    for df, x in ((n.generators, "late"), (n.links, "up")):
        df.at[x, "build_year"] = 2035
        df.at[x, "lifetime"] = 40.0
    rows, mw = cf.critical_feeders(
        n, hub_buses=["island", "crit", "mid"], import_links=["import_poc"]
    )
    assert not any(r["chained"] for r in rows)
    carried = mw[("crit",), "crit_feeder_2"]
    assert carried[:84].max() == 0.0 and carried[84:].min() == 20.0


def test_a_link_without_capacity_that_leads_to_no_supply_is_not_named():
    # The bus has a unit of its own; ``empty`` comes from a bus with nothing.
    n = _own_unit(_hub_with_one_critical_feeder())
    n.add("Bus", "nothing", carrier="AC")
    _second(n, "empty", bus0="nothing", p_nom=0.0)
    rows, _ = cf.critical_feeders(
        n, hub_buses=["island", "crit", "nothing"], import_links=["import_poc"]
    )
    assert [r["name"] for r in rows] == ["crit_feeder"]


@pytest.mark.parametrize("active", [True, False])
def test_a_candidate_or_store_that_is_switched_off_is_no_supply(active):
    n = _hub_with_one_critical_feeder()
    n.add(
        "Generator",
        "cand",
        bus="crit",
        carrier="gas",
        p_nom_extendable=True,
        active=active,
    )
    assert [r["own_units"] for r in _rows(n)[0]] == [active]
    n.remove("Generator", "cand")
    n.add("Store", "tank", bus="crit", carrier="battery", e_nom=30.0, active=active)
    assert [r["own_units"] for r in _rows(n)[0]] == [active]


def test_a_feeder_that_comes_with_its_bus_s_unit_is_not_chained():
    n = _second(_hub_with_one_critical_feeder(), bus0="mid")
    n.add("Bus", "mid", carrier="AC")
    n.add("Generator", "late", bus="mid", carrier="gas", p_nom=50.0)
    _second(n, "up", bus0="island", bus1="mid")
    n = _staged(n)
    for df, x in ((n.generators, "late"), (n.links, "crit_feeder_2")):
        df.at[x, "build_year"] = 2035
        df.at[x, "lifetime"] = 40.0
    rows, _ = cf.critical_feeders(
        n, hub_buses=["island", "crit", "mid"], import_links=["import_poc"]
    )
    assert not any(r["chained"] for r in rows)


@pytest.mark.parametrize("mwh, own", [(30.0, True), (0.0, False)])
def test_a_store_is_supply_of_its_own_by_its_energy(mwh, own):
    n = _hub_with_one_critical_feeder()
    n.add("Store", "bess", bus="crit", carrier="battery", e_nom=mwh)
    rows, _ = _rows(n)
    assert [r["own_units"] for r in rows] == [own]


def test_a_must_stay_on_bus_with_no_link_at_all_has_no_row():
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "alone", carrier="AC")
    n.buses.at["alone", "eh_critical"] = True
    n.add("Generator", "own", bus="alone", carrier="gas", p_nom=5.0)
    rows, _ = cf.critical_feeders(
        n, hub_buses=["island", "crit", "alone"], import_links=["import_poc"]
    )
    assert [r["name"] for r in rows] == ["crit_feeder"]


def test_a_feeder_without_capacity_gives_a_chained_bus_no_figure():
    """The chain has no bound, so the 0 MW feeder beside it brings none in."""
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "mid", carrier="AC")
    n.links.at["crit_feeder", "bus0"] = "mid"
    _second(n, "up", bus0="island", bus1="mid")
    _second(n, "none", p_nom=0.0)
    rows, mw = cf.critical_feeders(
        n, hub_buses=["island", "crit", "mid"], import_links=["import_poc"]
    )
    assert {r["name"]: r["model"] for r in rows} == {
        "crit_feeder": "unsampled",
        "none": "no_capacity",
    }
    assert cf.pocket_series(n, rows, feeder_mw=mw) == []


def test_a_unit_the_solve_did_not_build_is_no_supply_of_its_own():
    n = _hub_with_one_critical_feeder()
    n.add("Generator", "cand", bus="crit", carrier="gas", p_nom_extendable=True)
    n._objective = 1.0  # solved, and the candidate stayed at 0 MW
    rows, _ = _rows(n)
    assert [(r["model"], r["own_units"]) for r in rows] == [("composed", False)]


# ── what withholds a pass ───────────────────────────────────────────────


def test_two_feeders_that_can_fail_together_get_no_pass():
    n = _second(_hub_with_one_critical_feeder())
    n.links["common_mode_rate"] = float("nan")
    n.links.loc[["crit_feeder", "crit_feeder_2"], "common_mode_rate"] = 1e-3
    sec = _run(n, _pack()).sections["certification"]
    assert sec.payload["verdict"] == "inconclusive"
    assert "“crit_feeder” and “crit_feeder_2” can fail together" in sec.note


def test_the_review_says_why_such_feeders_get_no_pass():
    from services.adequacy.eh_review import review_report

    n = _second(_hub_with_one_critical_feeder())
    n.links["common_mode_rate"] = float("nan")
    n.links.loc[["crit_feeder", "crit_feeder_2"], "common_mode_rate"] = 1e-3
    review = review_report(_run(n, _pack()).model_dump())
    [f] = [x for x in review["findings"] if x["id"] == "certification_inconclusive"]
    assert "“crit_feeder” and “crit_feeder_2” can fail together" in str(f)
    assert "own units" not in str(f)
    # Beside a pocket that also holds the pass, both reasons stand.
    report = _run(n, _pack()).model_dump()
    fb = report["sections"]["certification"]["payload"]["feeder_bound"]
    fb["pockets"] = [
        {"buses": ["crit"], "feeders": ["crit_feeder"], "bound_h_per_year": 9.0}
    ]
    [f] = [
        x
        for x in review_report(report)["findings"]
        if x["id"] == "certification_inconclusive"
    ]
    # In the text itself, not only in the evidence beside it.
    assert (
        "own units" in f["recommendation"]
        and "can fail together" in f["recommendation"]
    )


def test_feeders_that_can_fail_together_are_named_whatever_the_verdict():
    n = _second(_hub_with_one_critical_feeder(), p_nom=6.0)
    n.links.at["crit_feeder", "p_nom"] = 6.0
    n.links["common_mode_rate"] = float("nan")
    n.links.loc[["crit_feeder", "crit_feeder_2"], "common_mode_rate"] = 1e-3
    sec = _run(n, _pack()).sections["certification"]
    assert sec.payload["verdict"] == "fail"
    said = sec.payload["critical_feeder_note"]
    assert "“crit_feeder” and “crit_feeder_2” each have a shared outage rate" in said
    assert "Those hours count as shortfall" in said


def test_one_tagged_feeder_beside_an_untagged_one_shares_nothing():
    n = _second(_hub_with_one_critical_feeder())
    n.links["common_mode_rate"] = float("nan")
    n.links.at["crit_feeder", "common_mode_rate"] = 1e-3
    assert _run(n, _pack()).sections["certification"].payload["verdict"] == "pass"


def test_a_tagged_feeder_that_leads_to_no_supply_shares_nothing():
    n = _second(_hub_with_one_critical_feeder(), bus0="nothing")
    n.add("Bus", "nothing", carrier="AC")
    n.links["common_mode_rate"] = 1e-3
    rows, _ = cf.critical_feeders(
        n, hub_buses=["island", "crit", "nothing"], import_links=["import_poc"]
    )
    assert not any(r.get("fails_with") for r in rows)


def test_more_than_twelve_feeders_get_no_figure_and_no_pass():
    n = _hub_with_one_critical_feeder()
    for i in range(12):
        _second(n, f"f{i:02d}")
    sec = _run(n, _pack()).sections["certification"]
    assert sec.payload["verdict"] == "inconclusive"
    assert "more than 12 feeders" in sec.note
    n.remove("Link", "f00")
    assert _run(n, _pack()).sections["certification"].payload["verdict"] == "pass"


# ── the simulated pocket ────────────────────────────────────────────────

H = 12


@pytest.fixture
def out_hours(monkeypatch):
    """Fix each feeder's outage hours, the same in every draw."""

    def fix(**hours):
        def chain(stream, u, H, draws, blocks, out, step_h=None):  # noqa: N803
            out[:] = True
            out[list(hours.get(u.name, ()))] = False

        monkeypatch.setattr(mc, "_unit_chain", chain)

    return fix


def _spec(load=5.0, mw=(6.0, 6.0), units=(), stores=()):
    names = [chr(97 + i) for i in range(len(mw))]
    return PocketSpec(
        name="it",
        feeders=tuple((x, 0.1, 10.0) for x in names),
        load=np.full(H, float(load)),
        units=tuple(units),
        stores=tuple(stores),
        feeder_mw=tuple(np.full(H, float(m)) for m in mw),
    )


def _one(spec, residual, units, storage=(), soc=1.0):
    inputs = MCInputs(
        units=tuple(units),
        residual=np.broadcast_to(np.asarray(residual, float), (H,)).copy(),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=tuple(storage),
        nyears=H / 8760.0,
        pockets=(spec,),
    )
    lole, eue = simulate(inputs, draws=2, seed=0, initial_soc_frac=soc)
    return float(lole[0]), float(eue[0])


def _unit(name, mw):
    return CoptUnit(name=name, capacity_mw=mw, q=0.0, mttr_hours=10.0)


def test_with_one_feeder_left_the_pocket_lacks_only_the_rest(out_hours):
    out_hours(a=[2, 3], b=[3, 4])
    # Load 10: 4 MW short in hours 2 and 4, 10 MW in hour 3.
    got = _one(_spec(load=10.0), 10.0, [_unit("hub", 50.0)])
    assert got == pytest.approx((3.0, 18.0))


def test_the_pockets_own_unit_adds_to_the_feeders_that_are_left(out_hours):
    out_hours(a=[2, 3], b=[3, 4])
    # Unit 4 MW: one feeder left covers the other 6; both out leave 6 short.
    spec = _spec(load=10.0, units=("g",))
    got = _one(spec, 10.0, [_unit("hub", 50.0), _unit("g", 4.0)])
    assert got == pytest.approx((1.0, 6.0))


def test_the_hub_gives_a_short_pocket_what_its_feeder_carries(out_hours):
    out_hours(a=[2])
    # Hub load 20 of which 10 the pocket's, hub plant 14. All in: 6 short in
    # the hub. Hour 2: the pocket takes 6, so the hub is 2 short and the
    # pocket 4: 6 MWh again, and one hour, not two.
    got = _one(_spec(load=10.0), 20.0, [_unit("hub", 14.0)])
    assert got == pytest.approx((12.0, 72.0))


def test_a_cut_off_pocket_gives_the_hub_nothing(out_hours):
    out_hours(a=[2])
    # Hub load 15 of which 5 the pocket's, hub plant 8, the pocket's own 9:
    # enough together. Hour 2: the pocket's 4 to spare stay there, 2 short.
    units = [_unit("hub", 8.0), _unit("own", 9.0)]
    assert _one(_spec(mw=(6.0,), units=("own",)), 15.0, units) == (1.0, 2.0)


def test_a_feeder_may_carry_nothing_in_some_hours(out_hours):
    out_hours()
    spec = _spec(mw=(6.0,))
    spec.feeder_mw[0][3:5] = 0.0
    again = PocketSpec("it", spec.feeders, spec.load, feeder_mw=spec.feeder_mw)
    assert _one(again, 5.0, [_unit("hub", 9.0)]) == (2.0, 10.0)


def test_a_short_pockets_battery_covers_what_the_feeder_does_not(out_hours):
    out_hours(a=[0, 1, 2])
    b = StorageSpec(
        "bat", p_nom_mw=10.0, e_nom_mwh=8.0, eff_store=1.0, eff_dispatch=1.0
    )
    # 4 MW missing: 8 MWh carry two of the three hours.
    got = _one(_spec(load=10.0, stores=("bat",)), 10.0, [_unit("hub", 50.0)], [b])
    assert got == pytest.approx((1.0, 4.0))


def test_a_battery_recharges_only_through_what_the_feeder_has_left(out_hours):
    # Load 5, 2 × 6 MW, empty 10 MW battery. Feeder a out in hours 0-5: 1 MW
    # of room, 6 MWh stored; both out in hour 6 (5 MWh used), 7 (1 left).
    out_hours(a=range(0, 8), b=[6, 7])
    b = StorageSpec(
        "bat", p_nom_mw=10.0, e_nom_mwh=50.0, eff_store=1.0, eff_dispatch=1.0
    )
    got = _one(_spec(stores=("bat",)), 5.0, [_unit("hub", 50.0)], [b], soc=0.0)
    assert got == pytest.approx((1.0, 4.0))


def test_two_batteries_share_the_room_of_the_feeder(out_hours):
    out_hours(a=range(0, 8), b=[6, 7])
    kw = dict(p_nom_mw=5.0, e_nom_mwh=25.0, eff_store=1.0, eff_dispatch=1.0)
    got = _one(
        _spec(stores=("x", "y")),
        5.0,
        [_unit("hub", 50.0)],
        [StorageSpec("x", **kw), StorageSpec("y", **kw)],
        soc=0.0,
    )
    assert got == pytest.approx((1.0, 4.0))


def test_the_hubs_own_battery_is_not_held_by_the_feeder(out_hours):
    out_hours(a=range(0, 12))
    b = StorageSpec(
        "hubbat", p_nom_mw=10.0, e_nom_mwh=50.0, eff_store=1.0, eff_dispatch=1.0
    )
    # Hub plant 15, load 5 for six hours (10 to spare, 50 stored in five),
    # then load 20: 5 MW short for six hours, 30 of the 50 MWh.
    got = _one(_spec(), [5.0] * 6 + [20.0] * 6, [_unit("hub", 15.0)], [b], soc=0.0)
    assert got == pytest.approx((0.0, 0.0))


def test_the_hubs_battery_charges_freely_beside_one_behind_a_short_feeder(out_hours):
    out_hours(a=range(0, 12))
    kw = dict(eff_store=1.0, eff_dispatch=1.0)
    # As above, with an empty battery in the pocket that has 1 MW of room: of
    # the 10 MW to spare it takes 1 and the hub's own the other 9.
    stores = [
        StorageSpec("bat", p_nom_mw=1.0, e_nom_mwh=1.0, **kw),
        StorageSpec("hubbat", p_nom_mw=10.0, e_nom_mwh=50.0, **kw),
    ]
    residual = [5.0] * 6 + [20.0] * 6
    got = _one(_spec(stores=("bat",)), residual, [_unit("hub", 15.0)], stores, soc=0.0)
    assert got == pytest.approx((0.0, 0.0))


def test_a_feeder_that_never_fails_has_its_own_path(out_hours):
    # Load 10, 6 MW each. Feeder a is out in two hours: 4 MW short. Feeder b
    # has an outage rate of 0 and stays in.
    out_hours(a=[2, 3], b=[2, 3])
    spec = _spec(load=10.0)
    spec = PocketSpec(
        **{**spec.__dict__, "feeders": (("a", 0.1, 10.0), ("b", 0.0, 10.0))}
    )
    assert _one(spec, 10.0, [_unit("hub", 50.0)]) == pytest.approx((2.0, 8.0))


def test_plans_with_other_feeder_sizes_do_not_share_a_stored_result():
    from services.adequacy.elcc import baseline_key

    def key(mw):
        inputs = MCInputs(
            units=(_unit("hub", 50.0),),
            residual=np.full(H, 5.0),
            weights=np.ones(H),
            periods=(("ALL", 0, H),),
            storage=(),
            nyears=1.0,
            pockets=(_spec(mw=mw),),
        )
        return baseline_key(
            inputs, draws=2, seed=0, cov_target=0.1, max_draws=2, batch=2
        )

    assert key((6.0, 6.0)) == key((6.0, 6.0))
    assert key((6.0, 6.0)) != key((6.0, 4.0))


def test_counting_the_combinations_of_twelve_feeders_stays_small():
    import tracemalloc
    from types import SimpleNamespace

    hours, n_f = 26280, 12
    rng = np.random.default_rng(0)
    up = rng.random((n_f, hours, 2)) > 0.3
    size = np.arange(1.0, n_f + 1)
    spec = PocketSpec(
        name="it",
        feeders=tuple((f"f{i}", 0.1, 10.0) for i in range(n_f)),
        load=np.where(np.arange(hours) < 1000, 50.0, 0.0),
        feeder_mw=tuple(np.full(hours, s) for s in size),
    )
    sink = {}
    tracemalloc.start()
    mc._PocketRun._count_states(SimpleNamespace(paths={"it": list(up)}), spec, sink)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 100e6
    # The same count straight from the paths.
    left = np.tensordot(size, up, axes=1)
    short = spec.load[:, None] - left > mc.SHORTFALL_TOL
    assert sink["it"] == np.count_nonzero(short)
    assert sum(c for k, c in sink.items() if k != "it") == sink["it"]


@pytest.mark.parametrize("draw_seed", [1, 2])
def test_feeders_that_each_carry_everything_change_no_draw(draw_seed):
    # Each feeder covers load + charging power: bit for bit the figure
    # without sizes, both kernels being one class.
    units = [
        CoptUnit("g1", 6.0, 0.1, 12.0),
        CoptUnit("g2", 5.0, 0.1, 12.0),
        CoptUnit("own", 3.0, 0.2, 12.0),
    ]
    store = StorageSpec(
        "bat", p_nom_mw=4.0, e_nom_mwh=8.0, eff_store=0.9, eff_dispatch=0.9
    )
    n_h = 600
    base = PocketSpec(
        name="it",
        feeders=(("a", 0.2, 10.0), ("b", 0.2, 10.0)),
        load=np.full(n_h, 5.0),
        units=("own",),
        stores=("bat",),
    )

    def run(mw):
        spec = PocketSpec(**{**base.__dict__, "feeder_mw": mw})
        inputs = MCInputs(
            units=tuple(units),
            residual=np.full(n_h, 10.0),
            weights=np.ones(n_h),
            periods=(("ALL", 0, n_h),),
            storage=(store,),
            nyears=1.0,
            pockets=(spec,),
        )
        return simulate(inputs, draws=64, seed=draw_seed)

    plain, wide, tight = (
        run(()),
        run((np.full(n_h, 9.0),) * 2),
        run((np.full(n_h, 5.5),) * 2),
    )
    np.testing.assert_array_equal(plain[0], wide[0])
    np.testing.assert_array_equal(plain[1], wide[1])
    # Under load + charging power the battery fills more slowly.
    assert tight[1].sum() > plain[1].sum()


def test_a_tie_between_feeder_and_load_is_no_shortage(out_hours):
    out_hours(a=[2])
    got = _one(_spec(load=6.0), 6.0, [_unit("hub", 50.0)])
    assert got == (0.0, 0.0)


@pytest.mark.parametrize(
    "bad",
    [
        (np.full(H, 6.0),),
        (np.full(H, -1.0),) * 2,
        (np.full(H, np.nan),) * 2,
        (np.full(3, 6.0),) * 2,
    ],
)
def test_sizes_that_do_not_fit_the_feeders_are_refused(bad):
    with pytest.raises(ValueError, match="feeder"):
        PocketSpec(
            name="it",
            feeders=(("a", 0.1, 10.0), ("b", 0.1, 10.0)),
            load=np.full(H, 1.0),
            feeder_mw=bad,
        )


# ── an outage that was never drawn ──────────────────────────────────────


@pytest.mark.parametrize(
    "drawn, states, added, said",
    [
        # Feeder a is out in hour 2, both are never out together: that state is
        # not a resolved 0. Its closed form: 0.1 × 0.1 of each of the 12 hours.
        (
            {"a": [2], "b": [4]},
            [(["a"], 2), (["b"], 2), (["a", "b"], 0)],
            0.12,
            "drew no hour with a and b out together",
        ),
        # Feeder a never fails in the draws: a alone, and a with b, are missing.
        (
            {"b": [4]},
            [(["a"], 0), (["b"], 2), (["a", "b"], 0)],
            12 * 0.1,
            "Some cases in which the feeders still in service carry less than the "
            "load did not come up in the simulation. Their calculated share, "
            "1.2 h/yr, is added to the upper end of the range.",
        ),
    ],
)
def test_each_short_state_never_drawn_counts_on_the_upper_end(
    out_hours, drawn, states, added, said
):
    out_hours(**drawn)
    inputs = MCInputs(
        units=(_unit("hub", 50.0),),
        residual=np.full(H, 10.0),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        storage=(),
        nyears=1.0,
        pockets=(_spec(load=10.0),),
    )
    res = mc.mc_adequacy(inputs, draws=2, seed=0, batch=2, max_draws=2)
    assert res["pocket_cut_cells_drawn"] == {"it": sum(c for _, c in states)}
    assert res["pocket_states_drawn"] == {
        "it": [{"out": out, "cells": c} for out, c in states]
    }
    p = cf.Pocket(
        buses=["it"],
        feeders=["a", "b"],
        u=0.01,
        load=np.full(H, 10.0),
        sampled=True,
        q={"a": 0.1, "b": 0.1},
        feeder_mw={"a": np.full(H, 6.0), "b": np.full(H, 6.0)},
    )
    rows = [{"name": x, "model": "sampled", "buses": ["it"]} for x in "ab"]
    out = cf.bound_undrawn(
        res, [p], rows, weights=np.ones(H), periods=inputs.periods, years=1.0
    )
    assert out["lole_ci"][1] == pytest.approx(res["lole_ci"][1] + added)
    assert rows[0]["lole_ci_h"] == pytest.approx([0.0, added])
    assert said in cf.certification_note(rows)


def test_a_study_simulates_a_backed_up_bus_on_the_feeder_that_is_left():
    # Two 6 MW feeders, 10 MW load, a 1 MW unit of its own that never fails:
    # 3 MW short with one feeder out, 9 MW with both.
    n = _second(_hub_with_one_critical_feeder(feeder_rate=0.1), p_nom=6.0, rate=0.1)
    n.links.at["crit_feeder", "p_nom"] = 6.0
    n.add(
        "Generator",
        "own",
        bus="crit",
        carrier="gas",
        p_nom=1.0,
        marginal_cost=9.0,
        outage_rate_value=1e-9,
        outage_rate_basis="EFORd",
        mttr_hours=1.0,
    )
    report = _run(n, _pack())
    sec = report.sections["certification"]
    assert {r["model"] for r in sec.payload["critical_feeders"]} == {"sampled"}
    assert report.mc_lole_h == pytest.approx(0.19 * 8760, rel=0.1)
    assert sec.payload["eue_mwh"] == pytest.approx(
        8760 * (0.18 * 3 + 0.01 * 9), rel=0.15
    )
    assert "carry less than" in sec.payload["critical_feeder_note"]


def test_a_link_without_capacity_gets_no_method_of_its_own():
    rows = [
        {"name": "f", "model": "sampled", "buses": ["crit"]},
        {"name": "g", "model": "no_capacity", "buses": ["crit"]},
    ]
    p = cf.Pocket(
        buses=["crit"], feeders=["f", "g"], u=0.01, load=np.ones(4), sampled=True
    )
    res = {"lole_hours": 0.0, "lole_ci": [0.0, 0.0]}
    res["pocket_cut_cells_drawn"] = {cf.mc_pocket_name(p): 0}
    out = cf.bound_undrawn(res, [p], rows, weights=np.ones(4), periods=None, years=1.0)
    assert out["lole_ci"] == pytest.approx([0.0, 0.04])
    assert rows[0]["method"] == cf.UNDRAWN_METHOD
    assert "method" not in rows[1] and "lole_ci_h" not in rows[1]


@pytest.mark.parametrize("sampled, join", [(False, "; "), (True, ". ")])
def test_the_note_is_a_chain_only_without_a_simulated_feeder(sampled, join):
    def row(name, model):
        return {"name": name, "model": model, "buses": ["crit"], "lole_h": None}

    rows = [row("a", "composed"), row("b", "no_outage_data")]
    if sampled:
        rows.append(row("c", "sampled"))
    note = cf.certification_note(rows)
    assert f"{join}b feeds a must-stay-on bus but has no usable outage data" in note


def test_a_simulated_bus_leaves_another_bus_s_figures_alone():
    # "crit" is simulated; "crit2" has a solar plant the simulation nets off,
    # so it stays a bound, its unbuilt second feeder included.
    n = _own_unit(_hub_with_one_critical_feeder())
    n.add("Carrier", "solar")
    n.add("Bus", "crit2", carrier="AC")
    n.buses["eh_critical"] = n.buses["eh_critical"].fillna(False).astype(bool)
    n.buses.at["crit2", "eh_critical"] = True
    n.add("Load", "clinic", bus="crit2", p_set=5.0)
    n.add(
        "Generator",
        "pv",
        bus="crit2",
        carrier="solar",
        p_nom=1.0,
        p_max_pu=np.linspace(0.0, 1.0, len(n.snapshots)),
    )
    _second(n, "f2", bus1="crit2")
    _second(n, "f2_off", bus1="crit2", active=False)
    rows = _run(n, _pack()).sections["certification"].payload["critical_feeders"]
    got = {r["name"]: (r["model"], r["upper_bound"]) for r in rows}
    assert got == {
        "crit_feeder": ("sampled", False),
        "f2": ("unsampled", True),
        "f2_off": ("no_capacity", True),
    }
