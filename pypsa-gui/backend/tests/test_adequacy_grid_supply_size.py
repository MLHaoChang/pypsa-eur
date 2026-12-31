# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
E4-51: a grid supply without outage data gives no more than its own size.

The hub study took such a grid as endless, up to the size of the Link, so a
connection contract smaller than the cable, or a supply shut at peak, read as
almost no shortfall. Every expected figure is counted here over all states.
"""

from __future__ import annotations

import itertools
import threading

import numpy as np
import pypsa
import pytest

from models.energy_hub import ImportOverlaySpec
from services.adequacy import eh_stages as ST
from services.adequacy import engine_revision as R
from services.adequacy.mc import mc_adequacy
from services.adequacy.mc_zonal import simulate_zonal_blocks

LOAD = np.array([6.0, 14.0, 23.0, 31.0, 38.0, 44.0])
WEIGHT = 20.0
SHUT = [1.0, 1.0, 1.0, 0.0, 0.0, 0.0]


def _site(
    supply=10.0, *, rate=None, avail=None, town=0.0, tie=0.002, eff=1.0, engine=0.01
):
    """The gatekeeper's site: one 5 MW engine (1 %) and a 60 MW Link (0.2 %)."""
    n = pypsa.Network()
    n.set_snapshots(range(len(LOAD)))
    n.snapshot_weightings.loc[:, :] = WEIGHT
    n.add("Bus", ["hub", "grid"], carrier="AC")
    n.add("Load", "site", bus="hub", p_set=LOAD)
    n.add("Generator", "engine", bus="hub", carrier="x", p_nom=5.0)
    if engine:
        n.generators.loc["engine", ["outage_rate_value", "mttr_hours"]] = [engine, 10.0]
    if supply is not None:
        n.add("Generator", "grid_supply", bus="grid", carrier="x", p_nom=supply)
        if avail is not None:
            n.generators_t.p_max_pu["grid_supply"] = avail
        if rate is not None:
            n.generators.loc["grid_supply", ["outage_rate_value", "mttr_hours"]] = [
                rate,
                10.0,
            ]
    if town:
        n.add("Load", "town", bus="grid", p_set=town)
    n.add("Link", "tie", bus0="grid", bus1="hub", p_nom=60.0, efficiency=eff)
    n.links["eh_role"] = "grid_import"
    if tie is not None:
        n.links.loc["tie", ["outage_rate_value", "mttr_hours"]] = [tie, 10.0]
    return n


def _counted(left, *, tie=0.002, eff=1.0, engine=0.01):
    """LOLE and EUE over every state; ``left``: MW the grid can spare per hour."""
    hours = mwh = 0.0
    brought = np.minimum(np.asarray(left) * eff, 60.0 * eff)
    for eng, link in itertools.product((0, 1), repeat=2):
        p = (1 - engine if eng else engine) * (
            (1 - (tie or 0.0)) if link else (tie or 0.0)
        )
        short = np.maximum(LOAD - 5.0 * eng - brought * link, 0.0)
        hours += p * (short > 1e-9).sum() * WEIGHT
        mwh += p * short.sum() * WEIGHT
    return hours, mwh


def _freeze(n):
    return ST.freeze_fixed_plan(n, None, threading.RLock(), overlay=ImportOverlaySpec())


CASES = {
    "small": (dict(supply=10.0), np.full(6, 10.0), 80.3),
    "shut at peak": (dict(supply=60.0, avail=SHUT), 60.0 * np.array(SHUT), 60.1),
    "its own town": (dict(supply=40.0, town=30.0), np.full(6, 10.0), 80.3),
    "firm link": (dict(supply=10.0, tie=None), np.full(6, 10.0), None),
}


@pytest.mark.parametrize("case", CASES)
def test_the_study_counts_what_the_grid_has_left(case):
    site, left, by_hand = CASES[case]
    tie = site.get("tie", 0.002)
    hours, mwh = _counted(left, tie=tie)
    if by_hand is not None:
        assert hours == pytest.approx(by_hand, abs=0.1)
    frozen = _freeze(_site(**site))
    if case == "shut at peak":
        # E4-38: the Link itself counts only while something can feed it, and what is left then fills it.
        assert frozen.zonal_inputs is None
        got = frozen.copt_metrics
        assert (got["lole_hours"], got["eue_mwh"]) == pytest.approx((hours, mwh))
        (note,) = [x for x in frozen.mc_inputs.fleet_notes if "tie" in x]
        assert "not counted in 3 of 6 time steps" in note
        return
    exact = frozen.copt_metrics["import_exact"]
    assert (exact["lole_hours"], exact["eue_mwh"]) == pytest.approx((hours, mwh))
    drawn = mc_adequacy(
        frozen.mc_inputs, draws=4000, seed=1, cov_target=0.0, max_draws=4000,
        blocks_fn=lambda _i, **kw: simulate_zonal_blocks(frozen.zonal_inputs, **kw),
    )  # fmt: skip
    assert drawn["lole_hours"] == pytest.approx(hours, rel=0.02)
    scope = frozen.scope
    assert scope["import_model"] == "zonal"
    assert scope["import_firmness"] == (
        "grid_limited" if tie is None else "outage_and_grid_limited"
    )
    (area,) = scope["grid_areas"]
    assert area["n_units"] == 0 and "none fails" in area["note"]
    assert area["limited"] is True and area["sampled"] is False
    assert "0 of 1 grid area(s) sampled (0 unit(s))" in scope["note"]
    assert "Behind tie no generator has outage data" in scope["note"]


def test_a_grid_that_almost_never_fails_reads_the_same():
    firm, drawn = (_freeze(_site(rate=q)) for q in (None, 1e-6))
    never, hardly = (f.copt_metrics["import_exact"] for f in (firm, drawn))
    assert never["lole_hours"] == pytest.approx(hardly["lole_hours"], rel=1e-4)
    (area,) = drawn.scope["grid_areas"]
    assert area["sampled"] is True and "limited" not in area


def test_what_is_left_is_measured_behind_the_links_losses():
    # 60 MW left arrive as 54 MW, all the Link can bring; 59 MW do not.
    assert _freeze(_site(60.0, eff=0.9)).zonal_inputs is None
    assert _freeze(_site(59.0, eff=0.9)).zonal_inputs is not None


@pytest.mark.parametrize("supply", [60.0, 500.0])
def test_a_grid_with_enough_changes_nothing(supply):
    frozen = _freeze(_site(supply))
    assert frozen.zonal_inputs is None
    assert frozen.scope["import_model"] == "sampled_unit"
    assert frozen.copt_metrics["lole_hours"] == pytest.approx(
        _counted(np.full(6, 60.0))[0]
    )


def test_a_supply_whose_size_nobody_knows_is_not_taken_for_none():
    def model():
        frozen = _freeze(n)
        assert frozen.zonal_inputs is None
        return frozen.scope["import_model"]

    n = _site(0.0)
    assert model() == "islanded"  # a fixed 0 MW brings nothing
    n.generators.loc["grid_supply", "p_nom_extendable"] = True
    assert model() != "islanded"  # its size waits for a solve
    n.generators_t.p["grid_supply"] = 0.0
    n.generators["p_nom_opt"], n._objective = [5.0, 0.0], 1.0
    assert model() == "islanded"  # solved, and nothing was built


def test_a_grid_fed_by_a_converter_is_not_taken_for_its_generators_alone():
    n = _site(10.0)
    n.add("Bus", "gas", carrier="gas")
    n.add("Generator", "well", bus="gas", carrier="gas", p_nom=500.0)
    n.add("Link", "plant", bus0="gas", bus1="grid", p_nom=200.0)
    n.links.loc["plant", "eh_role"] = ""
    assert _freeze(n).zonal_inputs is None
    # Nor does the well, on a bus without electricity, prove an older study right.
    assert R.outdated(_record(None, fleet_scope=_freeze(n).scope), n) is True


def test_links_that_bring_the_grid_no_other_power_do_not_lift_the_limit():
    n = _site(10.0)
    n.add("Bus", "grid_2", carrier="AC")
    n.add("Bus", ["gas", "hydrogen"], carrier=["gas", "H2"])
    n.add("Link", "line", bus0="grid_2", bus1="grid", p_nom=200.0)
    n.add("Link", "to_gas", bus0="grid", bus1="gas", p_nom=1.0)
    n.add("Link", "reformer", bus0="gas", bus1="hydrogen", p_nom=1.0)
    n.links.loc[["line", "to_gas", "reformer"], "eh_role"] = ""
    assert _freeze(n).scope["import_firmness"] == "outage_and_grid_limited"


def test_a_battery_beside_the_supply_does_not_lift_the_limit():
    from services.solver.split_storage import migrate_storage_unit

    for split in (False, True):
        n = _site(10.0)
        n.add(
            "StorageUnit",
            "bat",
            bus="grid",
            carrier="battery",
            p_nom=1.0,
            max_hours=2.0,
        )
        if split:
            migrate_storage_unit(n, "bat")
        frozen = _freeze(n)
        assert frozen.scope["import_firmness"] == "outage_and_grid_limited"
        # The analytic figure leaves storage out: that of the 10 MW alone.
        exact = frozen.copt_metrics["import_exact"]["lole_hours"]
        assert exact == pytest.approx(_counted(np.full(6, 10.0))[0])


def test_a_grid_with_no_supply_at_all_brings_nothing():
    # As in the solve: there is nothing there to import.
    exact = _freeze(_site(None)).copt_metrics
    assert exact["lole_hours"] == pytest.approx(_counted(np.zeros(6))[0])


def test_a_site_where_nothing_can_fail_is_still_refused():
    frozen = _freeze(_site(10.0, tie=None, engine=None))
    assert frozen.mc_inputs is None and frozen.mc_error
    # With a grid that can fail there is something to draw.
    assert _freeze(_site(10.0, rate=0.1, tie=None, engine=None)).mc_error is None


# ── Which stored studies are marked ────────────────────────────────────────


def _record(n, made_with=4, verdict=None, **payload):
    """A study without a goal: one with a verdict is marked whatever its grid is (E4-32)."""
    if n is not None:
        payload["fleet_scope"] = _freeze(n).scope
    pay = {"verdict": verdict, **payload}
    return {
        "study": "eh_study",
        "report": {"mc_lole_h": 1.0, "sections": {"certification": {"payload": pay}}},
        R.ENGINE_KEY: made_with,
    }


def _old_scope(n):
    """The scope a study from before the correction stored for ``n``."""
    big = n.copy()
    if "grid_supply" not in big.generators.index:
        big.add("Generator", "grid_supply", bus="grid", carrier="x")
    big.generators.loc["grid_supply", "p_nom"] = 1e4
    big.generators_t.p_max_pu = big.generators_t.p_max_pu.drop(
        columns="grid_supply", errors="ignore"
    )
    return _freeze(big).scope


@pytest.mark.parametrize("verdict", ["fail", "inconclusive", None])
@pytest.mark.parametrize(
    "site, old",
    [
        (dict(supply=10.0), True),
        (dict(supply=60.0, avail=SHUT), True),
        (dict(supply=500.0, town=30.0), True),  # its load may have been scaled up
        (dict(supply=500.0), False),
        (dict(supply=None), True),
    ],
)
def test_a_study_with_such_a_grid_is_out_of_date_and_one_without_stays(
    site, old, verdict
):
    n = _site(**site)
    scope = _old_scope(n)
    assert scope["import_model"] == "sampled_unit"
    rec = _record(None, verdict=verdict, fleet_scope=scope)
    assert R.outdated(rec, n) is (
        old or verdict is not None
    )  # E4-32 marks each verdict
    assert R.outdated(rec, None) is True  # no network at hand proves nothing
    rec[R.ENGINE_KEY] = R.ENGINE_REVISION
    assert R.outdated(rec, n) is False


def test_what_the_report_itself_proves_needs_no_network():
    """The grid's size alone is no cause here; what a battery does (revision 7) still needs the network."""

    def grid_may_bind(record):
        assert R.outdated(record) is True
        return R._firm_grid_may_bind(record["report"], None)

    assert grid_may_bind(_record(None, fleet_scope=_old_scope(_site(10.0)))) is True
    assert grid_may_bind(_record(None, fleet_scope={"mode": "whole_network"})) is False
    shut = _site(500.0)
    shut.links.loc["tie", "p_max_pu"] = 0.0
    assert grid_may_bind(_record(shut)) is False
    # A grid with outage data was always counted at its size.
    assert grid_may_bind(_record(_site(10.0, rate=0.1))) is False
    # The network at hand, whose own grid is too small, only shows that no storage is there (revision 10, E4-35).
    small = _site(10.0)
    whole = {"mode": "whole_network"}
    assert R.outdated(_record(None, fleet_scope=whole), small) is False
    assert R.outdated(_record(shut), small) is False
    assert R.outdated(_record(_site(10.0, rate=0.1)), small) is False


@pytest.mark.parametrize("scope", ["text", 3, [1], {}, {"mode": "hub_side"},
                                   {"mode": "hub_side", "import_link_models": [1]}])  # fmt: skip
def test_a_scope_it_cannot_read_is_marked_and_raises_nothing(scope):
    assert R.outdated(_record(None, fleet_scope=scope), _site(500.0)) is True


def test_a_study_without_a_stored_scope_is_spared_only_without_links():
    rec = {"study": "eh_study", R.ENGINE_KEY: 4,
           "report": {"pipeline": {"stages": [{"stage": "front", "status": "run"}]}}}  # fmt: skip
    n = _site(500.0)
    assert R.outdated(rec, n) is R.outdated(rec, None) is True
    n.remove("Link", "tie")
    n.remove(
        "Generator", "grid_supply"
    )  # behind no Link it would supply nothing (E4-38)
    assert R.outdated(rec, n) is False


def _reversed(supply):
    """The Link drawn from the site to the grid, importing backwards."""
    n = _site(supply)
    n.links.loc["tie", ["bus0", "bus1", "p_min_pu"]] = ["hub", "grid", -1.0]
    n.buses["eh_critical"] = [True, False]
    return n


def test_a_link_drawn_the_other_way_is_read_the_same():
    rec = _record(None, fleet_scope=_freeze(_reversed(500.0)).scope)
    assert R.outdated(rec, _reversed(500.0)) is False
    assert R.outdated(rec, _reversed(10.0)) is True


def test_a_supply_the_study_sized_itself_is_a_doubt():
    # The study solves a copy: the open network does not hold the size it built.
    n = _site(500.0)
    rec = _record(None, fleet_scope=_freeze(n).scope)
    n.generators.loc["grid_supply", "p_nom_extendable"] = True
    assert R.outdated(rec, n) is True
    n.generators.loc["grid_supply", "p_nom_opt"] = 500.0  # an earlier solve's
    assert R.outdated(rec, n) is True


def test_a_shortfall_generator_is_no_supply():
    n = _site(500.0)
    rec = _record(None, fleet_scope=_freeze(n).scope)
    n.generators.loc["grid_supply", "carrier"] = "load_shedding"
    assert R.outdated(rec, n) is True


def test_two_links_need_the_supply_for_both():
    n = _site(100.0)
    n.add("Link", "tie_2", bus0="grid", bus1="hub", p_nom=60.0)
    n.links.loc["tie_2", "eh_role"] = "grid_import"
    rec = _record(None, fleet_scope=_old_scope(n))
    assert R.outdated(rec, n) is True
    n.generators.loc["grid_supply", "p_nom"] = 120.0
    assert R.outdated(rec, n) is False
    n.links.loc["tie", "efficiency"] = 0.9  # 60 MW at the site take more from the grid
    assert R.outdated(rec, n) is True


def test_reading_the_mark_leaves_the_open_network_alone(monkeypatch):
    n = _site(500.0)
    rec = _record(None, fleet_scope=_freeze(n).scope)

    def no_copy(*_a, **_k):
        raise AssertionError("copied the open network")

    monkeypatch.setattr(type(n), "copy", no_copy)
    assert R.outdated(rec, n) is False


def test_a_link_the_network_no_longer_has_is_a_doubt():
    n = _site(500.0)
    rec = _record(None, fleet_scope=_freeze(n).scope)
    n.links = n.links.rename(index={"tie": "other"})
    assert R.outdated(rec, n) is True
