"""
DC 12a: the grid-connected control strategy rule engine (control_strategy.propose) and the
strength_outages rerun that credits proposed grid-forming units (GK A conditions A12-1 to A12-6).
"""

import copy
import dataclasses
import hashlib

import pandapower as pp
import pandas as pd
import pytest

from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
from gridspine.schema.contracts import ContractError
from gridspine.static import control_strategy as CS
from gridspine.static.control_strategy import (
    BusStrength,
    IslandUnit,
    Profile,
    Unit,
    propose,
)
from gridspine.static.strength_outages import (
    _credit,
    _sgen_indexes,
    outage_fault_levels,
)
from gridspine.templates.unit_params import load_unit_templates
from tests.gridspine.test_shortcircuit import HOUR, _hour_tables

# -------------------------------------------------------------- a fake rerun


class FakeRerun:
    """S_k'' = base + sum over GFM units of transfer[bus][gfm bus] * k * S_n; counts its calls."""

    def __init__(self, units, base, transfer=None):
        self.by_id = {u.id: u for u in units}
        self.base = dict(base)
        self.transfer = transfer or {}
        self.calls = []

    def __call__(self, gfm):
        self.calls.append(dict(gfm))
        out = dict(self.base)
        for uid, k in gfm.items():
            u = self.by_id[uid]
            for bus in out:
                t = self.transfer.get(bus, {}).get(u.bus, 1.0 if bus == u.bus else 0.0)
                out[bus] += t * k * u.mva
        return out


def _one_bus(escr, bess=(), others=(("PV1", "pv", 100.0),), q_c=0.0):
    """One converter bus 'B' and the PoC 'P', 'B' at worst-case ESCR ``escr`` before any GFM."""
    units = [Unit(i, k, "B", m) for i, k, m in others] + [
        Unit(i, "bess", "B", m) for i, m in bess
    ]
    p = sum(u.mva for u in units)
    sk = escr * p + q_c
    strength = {"B": BusStrength(sk, q_c), "P": BusStrength(sk, q_c)}
    return units, strength


def _rows(prop):
    return prop.rows.set_index("unit")


# -------------------------------------------------------------- R1 bands and edges


@pytest.mark.parametrize(
    "value, band, near",
    [
        (1.5, "very_weak", False),
        (1.8, "very_weak", True),
        (2.0, "very_weak", True),
        (2.19, "very_weak", True),
        (2.2, "weak", False),
        (2.25, "weak", False),
        (2.7, "weak", True),
        (3.0, "weak", True),
        (3.29, "weak", True),
        (3.31, "moderate", False),
        (4.5, "moderate", True),
        (5.0, "moderate", True),
        (5.49, "moderate", True),
        (5.5, "strong", False),
        (5.51, "strong", False),
        (20.0, "strong", False),
    ],
)
def test_band_edges_take_the_weaker_band_within_ten_percent(value, band, near):
    assert CS.band(value) == (band, near)


def test_strong_bus_keeps_gfl_and_the_profile_q_mode():
    units, strength = _one_bus(8.0, bess=(("B1", 50.0),))
    prop = propose(
        units,
        strength,
        poc="P",
        profile=Profile(q_mode="pf", clauses={"q": "SAGC 5.3"}),
    )
    r = _rows(prop)
    assert set(r["mode"]) == {"gfl_qu"}
    assert (r["band"] == "strong").all() and not r["near_edge"].any()
    assert (r["q_mode"] == "pf").all()
    assert all("R3" in x and "R4" not in x and "R5" not in x for x in r["rules"])
    assert not any(CS.NOTE_PLL in n for n in r["note"])
    assert any("profile: SAGC 5.3" in s for s in r.loc["PV1", "sources"])
    assert prop.reachable


def test_moderate_bus_flags_pll_and_adds_no_gfm():
    units, strength = _one_bus(4.0, bess=(("B1", 50.0),))
    r = _rows(propose(units, strength, poc="P", profile=Profile(q_mode="v_control")))
    assert (r["band"] == "moderate").all()
    assert set(r["mode"]) == {"gfl_qu"} and (r["q_mode"] == "v_control").all()
    assert all("R4" in x for x in r["rules"]) and all(
        CS.NOTE_PLL in n for n in r["note"]
    )
    assert not any(CS.NOTE_LOADS in n for n in r["note"])


def test_weak_bus_tops_up_bess_gfm_largest_first_until_clear_of_the_edge():
    units, strength = _one_bus(2.5, bess=(("B1", 40.0), ("B2", 60.0), ("B3", 60.0)))
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    prop = propose(units, strength, poc="P", rerun=fake)
    r = _rows(prop)
    assert r.loc["B2", "mode"] == "gfm_droop" and r.loc["B3", "mode"] == "gfm_droop"
    assert (
        r.loc["B1", "mode"] == "gfl_qu"
    )  # two 60s hold with one out; the 40 is not needed
    assert prop.escr_eff["B"] >= CS.ESCR_TARGET
    assert prop.reachable
    assert (
        r.loc["PV1", "q_mode"] == "q_of_v"
        and r.loc["PV1", "q_droop_pct"] == CS.Q_DROOP_DEFAULT_PCT
    )
    assert all(
        CS.NOTE_LOADS in n and CS.NOTE_PLL in n for n in r.loc[["PV1", "B1"], "note"]
    )
    assert "R5" in r.loc["B2", "rules"] and CS.SRC_TOPUP in r.loc["B2", "sources"]
    assert (
        CS.NOTE_GFM_POSSIBLE in r.loc["PV1", "note"]
        and CS.NOTE_GFM_POSSIBLE not in r.loc["B1", "note"]
    )
    # the PoC row, before and after
    assert prop.poc["escr_eff_after"] > prop.poc["escr_eff_before"]
    assert prop.poc["gfm_units"] == ["B2", "B3"]


def test_ties_break_by_unit_id():
    units, strength = _one_bus(2.5, bess=(("Bz", 60.0), ("Ba", 60.0), ("Bm", 60.0)))
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    r = _rows(propose(units, strength, poc="P", rerun=fake))
    assert sorted(r.index[r["mode"] == "gfm_droop"]) == ["Ba", "Bm"]
    assert r.loc["Bz", "mode"] == "gfl_qu"


def test_gfm_must_hold_with_the_largest_unit_out():
    """One large BESS alone lifts ESCR_eff past the target, but not with itself out: a second is added."""
    units, strength = _one_bus(
        0.8, bess=(("BIG", 300.0), ("SMALL", 50.0)), others=(("PV1", "pv", 100.0),)
    )
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    prop = propose(units, strength, poc="P", rerun=fake)
    r = _rows(prop)
    # S = 0.8 * 450 = 360. BIG alone: (360 + 300) / 150 = 4.4, but with BIG out 360 / 150 = 2.4.
    # BIG and SMALL: with BIG out (360 + 50) / 100 = 4.1.
    assert r.loc["BIG", "mode"] == "gfm_droop" and r.loc["SMALL", "mode"] == "gfm_droop"
    assert prop.reachable and prop.escr_eff["B"] == pytest.approx(7.1)
    assert {frozenset(c) for c in fake.calls} >= {
        frozenset({"BIG"}),
        frozenset({"BIG", "SMALL"}),
        frozenset({"SMALL"}),
    }


@pytest.mark.parametrize("escr, added", [(3.29, True), (3.31, False)])
def test_r5_target_is_the_three_edge_cleared_by_the_near_edge_margin(escr, added):
    units, strength = _one_bus(
        escr, bess=(("B1", 50.0), ("B2", 50.0)), others=(("PV1", "pv", 400.0),)
    )
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    r = _rows(propose(units, strength, poc="P", rerun=fake))
    assert bool(r["mode"].str.startswith("gfm").any()) is added
    assert CS.ESCR_TARGET == pytest.approx(3.3)


def test_exact_edges_two_three_five():
    for escr, name in ((2.0, "very_weak"), (3.0, "weak"), (5.0, "moderate")):
        units, strength = _one_bus(escr)
        r = _rows(propose(units, strength, poc="P"))
        assert r.loc["PV1", "band"] == name and r.loc["PV1", "near_edge"]


def test_very_weak_bus_needs_emt_and_q_of_v_even_when_the_profile_says_pf():
    units, strength = _one_bus(1.5, bess=(("B1", 10.0),))
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    prop = propose(units, strength, poc="P", rerun=fake, profile=Profile(q_mode="pf"))
    r = _rows(prop)
    assert all(CS.NOTE_EMT in n for n in r["note"])
    assert r.loc["PV1", "q_mode"] == "q_of_v"


def test_unreachable_with_storage_alone_uses_every_bess_with_bounded_reruns():
    units, strength = _one_bus(
        1.5,
        bess=(("B1", 10.0), ("B2", 5.0), ("B3", 5.0)),
        others=(("PV1", "pv", 500.0),),
    )
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    prop = propose(units, strength, poc="P", rerun=fake)
    r = _rows(prop)
    assert not prop.reachable
    assert (r.loc[["B1", "B2", "B3"], "mode"] == "gfm_droop").all()
    assert CS.NOTE_UNREACHABLE in r.loc["PV1", "note"]
    # one rerun per distinct GFM set: the empty set, each top-up step and each N-1 set (cached)
    assert len(fake.calls) <= 2 * (3 + 1)
    assert len({frozenset(c) for c in fake.calls}) == len(fake.calls)


def test_remote_gfm_credits_less_than_a_same_bus_one():
    """Two GFL buses; a BESS on the weak bus itself lifts it, a remote one at a 0.3 transfer does not."""

    def case(bess_bus):
        units = [
            Unit("PV1", "pv", "W", 100.0),
            Unit("PV2", "pv", "R", 100.0),
            Unit("B1", "bess", bess_bus, 60.0),
            Unit("B2", "bess", bess_bus, 60.0),
        ]
        strength = {
            "W": BusStrength(300.0, 0.0),
            "R": BusStrength(1600.0, 0.0),
            "P": BusStrength(2000.0, 0.0),
        }
        fake = FakeRerun(
            units,
            {b: s.sk_mva for b, s in strength.items()},
            transfer={"W": {"R": 0.3}, "P": {"R": 0.5, "W": 0.5}},
        )
        return propose(units, strength, poc="P", rerun=fake)

    same, remote = case("W"), case("R")
    assert same.reachable and same.escr_eff["W"] >= CS.ESCR_TARGET
    assert not remote.reachable and remote.escr_eff["W"] < same.escr_eff["W"]


# -------------------------------------------------------------- the fallback (A12-6)


def test_no_rerun_credits_same_bus_gfm_only_and_says_so():
    units = [
        Unit("PV1", "pv", "W", 100.0),
        Unit("B1", "bess", "R", 200.0),
        Unit("B2", "bess", "R", 200.0),
    ]
    strength = {
        "W": BusStrength(250.0, 0.0),
        "R": BusStrength(5000.0, 0.0),
        "P": BusStrength(3000.0, 0.0),
    }
    prop = propose(units, strength, poc="P")
    r = _rows(prop)
    assert prop.escr_eff["W"] == pytest.approx(2.5)  # remote B1/B2 credit nothing
    assert not prop.reachable
    assert all(CS.NOTE_NO_RERUN in n for n in r["note"])
    assert CS.NOTE_NO_RERUN in prop.poc["note"]


def test_no_rerun_same_bus_credit_is_k_gfm_min_times_rating():
    units = [
        Unit("PV1", "pv", "W", 100.0),
        Unit("B1", "bess", "W", 50.0, k_gfm_min=1.0),
        Unit("B2", "bess", "W", 50.0, k_gfm_min=0.6),
    ]
    strength = {"W": BusStrength(250.0, 0.0), "P": BusStrength(3000.0, 0.0)}
    prop = propose(units, strength, poc="P")
    # band ESCR on all 200 MVA installed = 1.25; with both GFM: (250 + 50 + 30) / 100
    assert prop.escr_eff["W"] == pytest.approx(3.3)
    assert prop.reachable is False  # with B1 (largest, id first) out: 2.8


# -------------------------------------------------------------- credit, headroom, settings


def test_rerun_credits_k_gfm_min_while_i_max_stays_the_setting():
    units, strength = _one_bus(1.5, bess=(("B1", 60.0), ("B2", 60.0)))
    units = [
        u if u.id != "B2" else dataclasses.replace(u, k_gfm_min=0.8) for u in units
    ]
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    r = _rows(propose(units, strength, poc="P", rerun=fake, i_max_pu=1.4))
    full = max(fake.calls, key=len)
    assert full == {"B1": 1.0, "B2": 0.8}
    assert r.loc["B1", "i_max_pu"] == 1.4 and r.loc["B2", "i_max_pu"] == 1.4


@pytest.mark.parametrize("i_max", [1.0, 1.09, 1.51, float("nan")])
def test_i_max_outside_the_signed_range_is_refused(i_max):
    units, strength = _one_bus(8.0)
    with pytest.raises(ContractError, match="i_max_pu"):
        propose(units, strength, poc="P", i_max_pu=i_max)


def test_gfm_settings_generic_and_profile_ranges():
    units, strength = _one_bus(8.0, bess=(("B1", 50.0),))
    r = _rows(propose(units, strength, poc="P", services=("grid_forming",)))
    assert (
        r.loc["B1", "mode"] == "gfm_droop"
        and r.loc["B1", "i_max_pu"] == CS.I_MAX_DEFAULT
    )
    assert r.loc["B1", "gfm_droop_pct_range"] == (2.0, 10.0)
    assert r.loc["B1", "h_s_range"] == (0.5, 10.0)
    assert r.loc["B1", "q_mode"] == "inherent_qv" and r.loc["B1", "q_droop_pct"] == 4.0
    assert CS.SRC_F in r.loc["B1", "sources"]
    prof = Profile(
        q_droop_pct=5.0,
        f_droop_pct=(0.5, 15.0),
        clauses={"f_droop": "SAGC 4.2", "q": "SAGC 5.3"},
    )
    r = _rows(
        propose(units, strength, poc="P", services=("grid_forming",), profile=prof)
    )
    assert r.loc["B1", "gfm_droop_pct_range"] == (1.0, 10.0)
    assert r.loc["B1", "q_droop_pct"] == 5.0
    assert any("SAGC 4.2" in s for s in r.loc["B1", "sources"])
    with pytest.raises(ContractError, match="GFM_BOUNDS"):
        propose(
            units,
            strength,
            poc="P",
            services=("grid_forming",),
            profile=Profile(f_droop_pct=(11.0, 12.0)),
        )


# -------------------------------------------------------------- R6 services, R7 island


def test_services_force_one_gfm_on_a_strong_grid():
    units, strength = _one_bus(8.0, bess=(("B1", 50.0), ("B2", 80.0)))
    r = _rows(
        propose(
            units,
            strength,
            poc="P",
            services=("synthetic_inertia",),
            profile=Profile(clauses={"services": "SAGC 6.1"}),
        )
    )
    assert r.loc["B2", "mode"] == "gfm_vsm" and r.loc["B1", "mode"] == "gfl_qu"
    assert (
        "R6" in r.loc["B2", "rules"] and "profile: SAGC 6.1" in r.loc["B2", "sources"]
    )
    r = _rows(propose(units, strength, poc="P", services=("grid_forming",)))
    assert r.loc["B2", "mode"] == "gfm_droop"


def test_frequency_services_alone_do_not_force_gfm():
    units, strength = _one_bus(8.0, bess=(("B1", 50.0),))
    r = _rows(
        propose(
            units,
            strength,
            poc="P",
            services=("frequency_containment", "fast_frequency_response"),
        )
    )
    assert set(r["mode"]) == {"gfl_fw"} and all("R6" in x for x in r["rules"])


def test_required_gfm_service_without_bess_is_noted():
    units, strength = _one_bus(8.0)
    r = _rows(propose(units, strength, poc="P", services=("grid_forming",)))
    assert r.loc["PV1", "mode"] == "gfl_qu" and CS.NOTE_NO_BESS in r.loc["PV1", "note"]


def test_island_forming_units_stay_gfm_with_their_tuned_settings():
    units, strength = _one_bus(8.0, bess=(("B1", 50.0), ("B2", 80.0)))
    island = {
        "B1": IslandUnit("gfm_vsm", droop_pct=4.0, h_s=3.0, i_max_pu=1.3),
        "PV1": IslandUnit("gfm_droop", 5.0),
    }
    r = _rows(
        propose(units, strength, poc="P", island=island, services=("grid_forming",))
    )
    assert r.loc["B1", "mode"] == "gfm_vsm" and r.loc["PV1", "mode"] == "gfm_droop"
    assert r.loc["B2", "mode"] == "gfl_qu"  # R6 is already met by the island units
    assert r.loc["B1", "gfm_droop_pct_range"] == (4.0, 4.0) and r.loc[
        "B1", "h_s_range"
    ] == (3.0, 3.0)
    assert r.loc["B1", "i_max_pu"] == 1.3
    assert (
        "R7" in r.loc["B1", "rules"]
        and "island plan: gfm_applied.json" in r.loc["B1", "sources"]
    )


def test_inertia_needs_a_vsm_unit_even_beside_a_droop_island_unit():
    units, strength = _one_bus(8.0, bess=(("B1", 50.0), ("B2", 80.0)))
    r = _rows(
        propose(
            units,
            strength,
            poc="P",
            services=("synthetic_inertia",),
            island={"B1": IslandUnit("gfm_droop", 4.0)},
        )
    )
    assert r.loc["B1", "mode"] == "gfm_droop" and r.loc["B2", "mode"] == "gfm_vsm"
    assert "R6" in r.loc["B2", "rules"]
    r = _rows(
        propose(
            units,
            strength,
            poc="P",
            services=("synthetic_inertia",),
            island={"B1": IslandUnit("gfm_vsm", 4.0, h_s=2.0)},
        )
    )
    assert r.loc["B2", "mode"] == "gfl_qu"


def test_a_tuned_island_i_max_below_the_proposal_range_is_kept():
    units, strength = _one_bus(8.0, bess=(("B1", 50.0),))
    r = _rows(
        propose(
            units,
            strength,
            poc="P",
            island={"B1": IslandUnit("gfm_droop", 4.0, i_max_pu=1.0)},
        )
    )
    assert r.loc["B1", "i_max_pu"] == 1.0
    with pytest.raises(ContractError, match="at least 1"):
        propose(
            units,
            strength,
            poc="P",
            island={"B1": IslandUnit("gfm_droop", 4.0, i_max_pu=0.9)},
        )


def test_island_units_count_towards_the_weak_bus_target():
    units, strength = _one_bus(2.5, bess=(("B1", 60.0), ("B2", 60.0), ("B3", 60.0)))
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    r = _rows(
        propose(
            units,
            strength,
            poc="P",
            rerun=fake,
            island={"B1": IslandUnit("gfm_droop", 4.0)},
        )
    )
    assert (
        r.loc["B1", "mode"] == "gfm_droop"
        and (r["mode"].str.startswith("gfm")).sum() == 2
    )


# -------------------------------------------------------------- rows, inputs


def test_every_row_carries_label_rules_and_sources():
    units, strength = _one_bus(
        2.5,
        bess=(("B1", 60.0), ("B2", 60.0)),
        others=(("PV1", "pv", 100.0), ("U1", "ups", 50.0)),
    )
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    prop = propose(units, strength, poc="P", rerun=fake)
    assert list(prop.rows.columns) == list(CS.COLUMNS)
    r = _rows(prop)
    assert all(n.endswith(CS.LABEL) for n in r["note"]) and all(
        "R10" in x for x in r["rules"]
    )
    assert all(len(s) > 0 for s in r.drop(index="U1")["sources"])
    assert r.loc["U1", "mode"] == "load" and CS.NOTE_LOAD in r.loc["U1", "note"]
    assert prop.ledger == CS.LEDGER and any("k_gfm_min" in x for x in prop.ledger)


def test_load_rows_carry_the_weak_bus_and_no_rerun_notes():
    units, strength = _one_bus(1.5, others=(("PV1", "pv", 100.0), ("U1", "ups", 50.0)))
    r = _rows(propose(units, strength, poc="P"))
    assert (
        r.loc["U1", "band"] == "weak"
    )  # 225 MVA over the PV's 100: the UPS is not counted
    note = r.loc["U1", "note"]
    assert CS.NOTE_LOAD in note and CS.NOTE_LOADS in note and CS.NOTE_NO_RERUN in note
    assert note.endswith(CS.LABEL) and r.loc["U1", "sources"] == (CS.SRC_GFM_KIND,)
    units, strength = _one_bus(8.0, others=(("PV1", "pv", 100.0), ("U1", "ups", 50.0)))
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    note = _rows(propose(units, strength, poc="P", rerun=fake)).loc["U1", "note"]
    assert CS.NOTE_LOADS not in note and CS.NOTE_NO_RERUN not in note


def test_a_rerun_missing_a_bus_is_a_contract_error():
    units, strength = _one_bus(2.5, bess=(("B1", 60.0),))
    with pytest.raises(ContractError, match="no S_k''"):
        propose(units, strength, poc="P", rerun=lambda gfm: {"B": 1000.0})


def test_ups_is_not_in_the_installed_mva():
    units = [Unit("PV1", "pv", "B", 100.0), Unit("U1", "ups", "B", 400.0)]
    strength = {"B": BusStrength(800.0, 0.0), "P": BusStrength(800.0, 0.0)}
    r = _rows(propose(units, strength, poc="P"))
    assert r.loc["PV1", "escr_worst"] == pytest.approx(8.0)


def test_q_c_is_deducted_and_missing_escr_falls_back_to_scr_with_a_note():
    units = [Unit("PV1", "pv", "B", 100.0)]
    r = _rows(
        propose(
            units, {"B": BusStrength(600.0, 100.0), "P": BusStrength(600.0)}, poc="P"
        )
    )
    assert (
        r.loc["PV1", "escr_worst"] == pytest.approx(5.0)
        and CS.NOTE_SCR not in r.loc["PV1", "note"]
    )
    r = _rows(
        propose(units, {"B": BusStrength(600.0), "P": BusStrength(600.0)}, poc="P")
    )
    assert (
        r.loc["PV1", "escr_worst"] == pytest.approx(6.0)
        and CS.NOTE_SCR in r.loc["PV1", "note"]
    )


@pytest.mark.parametrize(
    "units, strength, kw, match",
    [
        ([Unit("A", "diesel", "B", 1.0)], {"B": BusStrength(10.0)}, {}, "kind"),
        (
            [Unit("A", "pv", "B", 1.0), Unit("A", "pv", "B", 1.0)],
            {"B": BusStrength(10.0)},
            {},
            "duplicate",
        ),
        ([Unit("A", "pv", "X", 1.0)], {"B": BusStrength(10.0)}, {}, "no strength"),
        ([Unit("A", "pv", "B", 0.0)], {"B": BusStrength(10.0)}, {}, "mva"),
        (
            [Unit("A", "pv", "B", 1.0, k_gfm_min=-1.0)],
            {"B": BusStrength(10.0)},
            {},
            "k_gfm_min",
        ),
        ([Unit("A", "pv", "B", 1.0)], {"B": BusStrength(float("nan"))}, {}, "finite"),
        ([Unit("A", "pv", "B", 1.0)], {"B": BusStrength(10.0, -1.0)}, {}, "q_c"),
        (
            [Unit("A", "pv", "B", 1.0)],
            {"B": BusStrength(10.0)},
            {"services": ("black_start",)},
            "unknown services",
        ),
        (
            [Unit("A", "pv", "B", 1.0)],
            {"B": BusStrength(10.0)},
            {"profile": Profile(q_mode="q_auto")},
            "q_mode",
        ),
        (
            [Unit("A", "pv", "B", 1.0)],
            {"B": BusStrength(10.0)},
            {"island": {"A": IslandUnit("gfl_fw", 4.0)}},
            "mode",
        ),
        (
            [Unit("A", "ups", "B", 1.0)],
            {"B": BusStrength(10.0)},
            {"island": {"A": IslandUnit("gfm_droop", 4.0)}},
            "island unit",
        ),
    ],
)
def test_bad_inputs_are_contract_errors(units, strength, kw, match):
    with pytest.raises(ContractError, match=match):
        propose(units, strength, poc="B", **kw)


def test_unknown_poc_is_refused():
    with pytest.raises(ContractError, match="PoC"):
        propose([Unit("A", "pv", "B", 1.0)], {"B": BusStrength(10.0)}, poc="P")


# -------------------------------------------------------------- the rerun on a real network


@pytest.fixture(scope="module")
def case39():
    net = load_case39_res()
    reg = registry_from_net(net)
    t = load_unit_templates()
    d, l = _hour_tables(net, reg)
    return net, reg, t, d, l


@pytest.fixture(scope="module")
def shared(case39):
    """case39 with S_BUS_34 moved onto BUS_33, beside W_BUS_33: two converters on one bus."""
    net = copy.deepcopy(case39[0])
    net.sgen.loc[net.sgen["name"] == "S_BUS_34", "bus"] = int(
        net.bus.index[net.bus["name"] == "BUS_33"][0]
    )
    return net


def _digest(f):
    return hashlib.sha256(
        (f.intact.round(6).to_csv() + f.outages.round(6).to_csv() + f.method).encode()
    ).hexdigest()


def test_default_outage_fault_levels_are_unchanged(case39):
    """A12-1: no judged / current_sources gives the master output (digest taken on master 2410bb08)."""
    net, reg, t, d, l = case39
    f = outage_fault_levels(
        net, d, l, HOUR, reg, t, ["BUS_04", "BUS_08", "BUS_33"], cap=100
    )
    assert (
        _digest(f) == "ca3e2500fb9973d4036c0dcf1157f7a3b8d908f4ac45568ce605f3777ffe018c"
    )


def test_same_bus_gfm_stays_in_service_and_is_credited_k_times_rating(case39, shared):
    """GK A condition: only the judged GFL unit goes out; the same-bus GFM credits k * S_n (A12-3)."""
    _, reg, t, d, l = case39
    before = copy.deepcopy(shared)
    base = outage_fault_levels(
        shared, d, l, HOUR, reg, t, ["BUS_33"], cap=3, judged=["W_BUS_33"]
    )
    gfm = outage_fault_levels(
        shared,
        d,
        l,
        HOUR,
        reg,
        t,
        ["BUS_33"],
        cap=3,
        judged=["W_BUS_33"],
        current_sources={"S_BUS_34": 0.8},
    )
    s_n = float(t.units.at["S_BUS_34", "mbase_mva"])
    assert (gfm.intact - base.intact)["BUS_33"] == pytest.approx(0.8 * s_n, rel=1e-6)
    assert (gfm.outages - base.outages)["BUS_33"].dropna().tolist() == pytest.approx(
        [0.8 * s_n] * len(base.outages["BUS_33"].dropna()), rel=1e-6
    )
    # A12-2: the caller's net is unchanged
    for table in ("sgen", "ext_grid", "line", "gen", "bus"):
        pd.testing.assert_frame_equal(getattr(shared, table), getattr(before, table))


def test_remote_gfm_credits_strictly_less_than_same_bus(case39):
    net, reg, t, d, l = case39
    base = outage_fault_levels(
        net, d, l, HOUR, reg, t, ["BUS_33"], cap=3, judged=["W_BUS_33"]
    )
    rem = outage_fault_levels(
        net,
        d,
        l,
        HOUR,
        reg,
        t,
        ["BUS_33"],
        cap=3,
        judged=["W_BUS_33"],
        current_sources={"W_BUS_35": 1.0},
    )
    gain = float((rem.intact - base.intact)["BUS_33"])
    assert 0 < gain < float(t.units.at["W_BUS_35", "mbase_mva"])


def test_below_1_kv_the_probe_takes_the_lv_minimum_case_grid_impedance():
    """Below 1 kV the minimum case's c is 0.95 (IEC 60909-0 Table 1, 10 % tolerance)."""
    n = pp.create_empty_network()
    a, b, d = (pp.create_bus(n, 0.4, name=x) for x in "ABD")
    pp.create_ext_grid(
        n, a, s_sc_min_mva=10.0, rx_min=0.0, s_sc_max_mva=20.0, rx_max=0.3
    )
    pp.create_line_from_parameters(n, a, b, 0.1, 0.0, 0.08, 0.0, 1.0)
    pp.create_line_from_parameters(n, a, d, 0.1, 0.0, 0.08, 0.0, 1.0)
    remote = pp.create_sgen(n, d, p_mw=0.0, sn_mva=0.5, k=1.0, current_source=True)
    x_g, x_ab = 0.95 * 0.4**2 / 10.0, 0.1 * 0.08
    assert _credit(n, [b], ["B"], {remote: 1.0}, "t")["B"] == pytest.approx(
        0.5 * x_g / (x_g + x_ab), rel=1e-9
    )


def test_remote_transfer_matches_the_hand_computed_impedance_ratio():
    """
    A12-3: grid at A, lines A-B and A-D (reactive); a current source at D adds
    k * S_n * X_g / (X_g + X_AB) at B, with X_g = c_min * U^2 / S_sc_min: the minimum case's grid
    impedance, which the max-case probe is given (c_max / c_min applied to S_sc; GK A on #2685).
    """
    n = pp.create_empty_network()
    a, b, d = (pp.create_bus(n, 110.0, name=x) for x in "ABD")
    pp.create_ext_grid(
        n, a, s_sc_min_mva=1000.0, rx_min=0.0, s_sc_max_mva=5000.0, rx_max=0.3
    )
    pp.create_line_from_parameters(n, a, b, 10.0, 0.0, 0.4, 0.0, 1.0)
    pp.create_line_from_parameters(n, a, d, 10.0, 0.0, 0.4, 0.0, 1.0)
    remote = pp.create_sgen(n, d, p_mw=0.0, sn_mva=50.0, k=1.0, current_source=True)
    local = pp.create_sgen(n, b, p_mw=0.0, sn_mva=30.0, k=1.0, current_source=True)
    before = copy.deepcopy(n)
    x_g, x_ab = 1.0 * 110.0**2 / 1000.0, 10.0 * 0.4
    assert _credit(n, [b], ["B"], {remote: 1.0}, "t")["B"] == pytest.approx(
        50.0 * x_g / (x_g + x_ab), rel=1e-9
    )
    assert _credit(n, [b], ["B"], {local: 1.3}, "t")["B"] == pytest.approx(
        39.0, rel=1e-9
    )
    pd.testing.assert_frame_equal(n.sgen, before.sgen)
    pd.testing.assert_frame_equal(n.ext_grid, before.ext_grid)


@pytest.mark.parametrize(
    "kw, match",
    [
        ({"judged": ["NOPE"]}, "not an sgen"),
        ({"current_sources": {"NOPE": 1.0}}, "not an sgen"),
        ({"current_sources": {"W_BUS_35": -1.0}}, "k must be"),
        (
            {"judged": ["W_BUS_33"], "current_sources": {"W_BUS_33": 1.0}},
            "both judged and credited",
        ),
    ],
)
def test_bad_rerun_arguments_are_contract_errors(case39, kw, match):
    net, reg, t, d, l = case39
    with pytest.raises(ContractError, match=match):
        outage_fault_levels(net, d, l, HOUR, reg, t, ["BUS_33"], cap=3, **kw)


def test_duplicate_sgen_names_are_refused_and_an_empty_judged_set_takes_nothing_out(
    case39,
):
    net, reg, t, d, l = case39
    sgen = pd.DataFrame({"name": ["G1", "G1", "G2"]}, index=[4, 7, 9])
    with pytest.raises(ContractError, match="more than one sgen"):
        _sgen_indexes(sgen, {"G1": 1.0}, "current source")
    assert _sgen_indexes(sgen, {"G2": 0.5}, "current source") == {9: 0.5}
    none = outage_fault_levels(net, d, l, HOUR, reg, t, ["BUS_33"], cap=3, judged=[])
    assert none.intact["BUS_33"] == pytest.approx(
        outage_fault_levels(net, d, l, HOUR, reg, t, ["BUS_33"], cap=3).intact["BUS_33"]
    )


def test_same_bus_gfm_raises_escr_eff_through_strength_rerun(case39, shared):
    """
    End to end: W_BUS_33 (GFL) and S_BUS_34 (as a BESS) share BUS_33; the rerun keeps the
    BESS in service as GFM and lifts BUS_33's ESCR_eff by its k_gfm_min * S_n / P_GFL.
    """
    _, reg, t, d, l = case39
    s_n = float(t.units.at["S_BUS_34", "mbase_mva"])
    units = [
        Unit("W_BUS_33", "wind", "BUS_33", float(t.units.at["W_BUS_33", "mbase_mva"])),
        Unit("S_BUS_34", "bess", "BUS_33", s_n, k_gfm_min=1.0),
    ]
    rerun = CS.strength_rerun(
        shared, d, l, HOUR, reg, t, units, ["BUS_33", "BUS_04"], cap=3
    )
    none, with_gfm = rerun({}), rerun({"S_BUS_34": 1.0})
    assert with_gfm["BUS_33"] == pytest.approx(none["BUS_33"] + s_n, rel=1e-6)
    assert with_gfm["BUS_04"] > none["BUS_04"]
    strength = {
        "BUS_33": BusStrength(none["BUS_33"], 0.0),
        "BUS_04": BusStrength(none["BUS_04"], 0.0),
    }
    prop = propose(
        units, strength, poc="BUS_04", rerun=rerun, services=("grid_forming",)
    )
    p_gfl = units[0].mva
    assert prop.escr_eff["BUS_33"] == pytest.approx(
        (none["BUS_33"] + s_n) / p_gfl, rel=1e-6
    )
    assert prop.escr_eff["BUS_33"] > none["BUS_33"] / p_gfl


# -------------------------------------------------------------- edges the mutants found


@pytest.mark.parametrize(
    "units, strength, kw, match",
    [
        ([Unit("A", "pv", "B", 1.0)], {"B": BusStrength(True)}, {}, "finite"),
        ([Unit("A", "pv", "B", None)], {"B": BusStrength(10.0)}, {}, "finite"),
        (
            [Unit("A", "pv", "B", 1.0)],
            {"B": BusStrength(0.0)},
            {},
            "sk_mva must be > 0",
        ),
        (
            [Unit("A", "pv", "B", 1.0)],
            {"B": BusStrength(10.0)},
            {"profile": Profile(q_droop_pct=0.0)},
            "q_droop_pct",
        ),
        (
            [Unit("A", "pv", "B", 1.0)],
            {"B": BusStrength(10.0)},
            {"profile": Profile(f_droop_pct=(0.0, 5.0))},
            "f_droop",
        ),
        (
            [Unit("A", "pv", "B", 1.0)],
            {"B": BusStrength(10.0)},
            {"profile": Profile(f_droop_pct=(6.0, 5.0))},
            "f_droop",
        ),
        (
            [Unit("A", "pv", "B", 1.0)],
            {"B": BusStrength(10.0)},
            {"island": {"Z": IslandUnit("gfm_droop", 4.0)}},
            "island unit",
        ),
        (
            [Unit("A", "pv", "B", 1.0)],
            {"B": BusStrength(10.0)},
            {"i_max_pu": "1.2"},
            "i_max_pu",
        ),
    ],
)
def test_more_bad_inputs_are_contract_errors(units, strength, kw, match):
    with pytest.raises(ContractError, match=match):
        propose(units, strength, poc="B", **kw)


def test_boundary_inputs_are_accepted():
    units = [
        Unit("A", "bess", "B", 1.0, k_gfm_min=0.0),
        Unit("U", "ups", "X", 1.0),
    ]  # a UPS needs no strength
    strength = {"B": BusStrength(10.0)}
    for i_max in (1.1, 1.5):
        propose(units, strength, poc="B", i_max_pu=i_max)
    r = _rows(
        propose(
            units,
            strength,
            poc="B",
            services=("grid_forming",),
            profile=Profile(f_droop_pct=(10.0, 12.0)),
        )
    )
    assert r.loc["A", "gfm_droop_pct_range"] == (10.0, 10.0)
    r = _rows(
        propose(
            units,
            strength,
            poc="B",
            services=("grid_forming",),
            profile=Profile(f_droop_pct=(5.0, 5.0)),
        )
    )
    assert r.loc["A", "gfm_droop_pct_range"] == (5.0, 5.0)


def test_a_bus_weak_by_dc11_but_strong_by_the_rerun_gets_no_gfm():
    units, strength = _one_bus(2.5, bess=(("B1", 60.0), ("B2", 60.0)))
    fake = FakeRerun(units, {"B": 5000.0, "P": 5000.0})
    prop = propose(units, strength, poc="P", rerun=fake)
    assert set(prop.rows["mode"]) == {"gfl_qu"} and prop.reachable
    assert fake.calls == [{}]


def test_an_island_bess_keeps_its_mode_and_rule_through_the_top_up():
    units, strength = _one_bus(2.5, bess=(("B1", 60.0), ("B2", 60.0), ("B3", 60.0)))
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    r = _rows(
        propose(
            units,
            strength,
            poc="P",
            rerun=fake,
            island={"B1": IslandUnit("gfm_vsm", 4.0, h_s=2.0)},
        )
    )
    assert r.loc["B1", "mode"] == "gfm_vsm" and "R7" in r.loc["B1", "rules"]
    assert CS.SRC_TOPUP not in r.loc["B1", "sources"]


def test_poc_row_and_band_sources():
    units, strength = _one_bus(2.5, bess=(("B1", 60.0), ("B2", 60.0), ("B3", 60.0)))
    fake = FakeRerun(units, {b: s.sk_mva for b, s in strength.items()})
    prop = propose(units, strength, poc="P", rerun=fake)
    # S = 2.5 * 280 = 700 at the PoC, which the fake credits nothing from bus B; GFL after: PV1 100 + B1 60
    assert prop.poc["escr_eff_before"] == pytest.approx(2.5)
    assert prop.poc["escr_eff_after"] == pytest.approx(700.0 / 160.0)
    assert CS.SRC_BAND_5 not in _rows(prop).loc["PV1", "sources"]
    units, strength = _one_bus(8.0)
    assert (
        CS.SRC_BAND_5 in _rows(propose(units, strength, poc="P")).loc["PV1", "sources"]
    )


def test_strength_rerun_judges_only_the_gfl_sources_at_its_buses(monkeypatch):
    import gridspine.static.strength_outages as SO

    seen = {}

    def fake(
        net,
        dispatch,
        loads,
        hour,
        registry,
        templates,
        buses,
        *,
        cap,
        n2,
        judged,
        current_sources,
    ):
        seen.update(judged=sorted(judged), current_sources=current_sources, buses=buses)
        intact = pd.Series({b: 100.0 for b in buses})
        outages = pd.DataFrame(
            {b: [80.0, float("nan")] for b in buses}, index=["o1", "o2"]
        )
        return SO.OutageFaultLevels(intact=intact, outages=outages, method="full N-1")

    monkeypatch.setattr(SO, "outage_fault_levels", fake)
    units = [
        Unit("G1", "pv", "A", 1.0),
        Unit("G2", "bess", "A", 1.0),
        Unit("U1", "ups", "A", 1.0),
        Unit("G3", "wind", "C", 1.0),
    ]
    rerun = CS.strength_rerun(None, None, None, 0, None, None, units, ["A", "P"], cap=3)
    assert rerun({"G2": 0.7}) == {"A": 80.0, "P": 80.0}
    assert seen["judged"] == ["G1"] and seen["current_sources"] == {"G2": 0.7}

    def islanded(*a, **k):
        b = a[6]
        return SO.OutageFaultLevels(
            intact=pd.Series({x: float("nan") for x in b}),
            outages=pd.DataFrame({x: [float("nan")] for x in b}, index=["o1"]),
            method="",
        )

    monkeypatch.setattr(SO, "outage_fault_levels", islanded)
    with pytest.raises(ContractError, match="no finite fault level"):
        CS.strength_rerun(None, None, None, 0, None, None, units, ["A"], cap=3)({})


@pytest.mark.parametrize("k", [True, "1.0", float("nan"), -0.1])
def test_bad_current_source_k_is_refused(case39, k):
    net, reg, t, d, l = case39
    with pytest.raises(ContractError, match="k must be"):
        outage_fault_levels(
            net, d, l, HOUR, reg, t, ["BUS_33"], cap=3, current_sources={"W_BUS_35": k}
        )


def test_the_rerun_takes_out_only_the_judged_units(case39, shared, monkeypatch):
    """GK A condition, read on the solved nets: the judged GFL unit is out and the same-bus GFM in."""
    import gridspine.static.strength_outages as SO

    _, reg, t, d, l = case39
    states, real = [], SO._solve

    def spy(net, bus_idx, buses, what):
        states.append(dict(zip(net.sgen["name"], net.sgen["in_service"].astype(bool))))
        return real(net, bus_idx, buses, what)

    monkeypatch.setattr(SO, "_solve", spy)
    outage_fault_levels(
        shared,
        d,
        l,
        HOUR,
        reg,
        t,
        ["BUS_33"],
        cap=3,
        judged=["W_BUS_33"],
        current_sources={"S_BUS_34": 1.0},
    )
    assert states and all(
        not s["W_BUS_33"] and s["S_BUS_34"] and s["W_BUS_35"] for s in states
    )
    states.clear()
    outage_fault_levels(shared, d, l, HOUR, reg, t, ["BUS_33"], cap=3)
    assert all(
        not s["W_BUS_33"] and not s["S_BUS_34"] and s["W_BUS_35"] for s in states
    )


def test_a_zero_k_current_source_credits_nothing(case39):
    net, reg, t, d, l = case39
    base = outage_fault_levels(
        net, d, l, HOUR, reg, t, ["BUS_33"], cap=3, judged=["W_BUS_33"]
    )
    zero = outage_fault_levels(
        net,
        d,
        l,
        HOUR,
        reg,
        t,
        ["BUS_33"],
        cap=3,
        judged=["W_BUS_33"],
        current_sources={"W_BUS_35": 0.0},
    )
    assert zero.intact["BUS_33"] == pytest.approx(base.intact["BUS_33"], rel=1e-9)


def test_a_failed_credit_solve_is_a_contract_error(case39, monkeypatch):
    import gridspine.static.strength_outages as SO

    net, reg, t, d, l = case39
    real = SO.sc.calc_sc

    def fail_max(net, *a, case="max", **k):
        if case == "max":
            raise RuntimeError("boom")
        return real(net, *a, case=case, **k)

    monkeypatch.setattr(SO.sc, "calc_sc", fail_max)
    with pytest.raises(ContractError, match="current-source credit failed"):
        outage_fault_levels(
            net,
            d,
            l,
            HOUR,
            reg,
            t,
            ["BUS_33"],
            cap=3,
            current_sources={"W_BUS_35": 1.0},
        )


def test_any_single_gfm_out_not_only_the_largest():
    """
    GK A N1: a small same-bus GFM matters more than a large remote one. S_W = 285 MVA, P_GFL 100:
    SMALL (50 MVA at W) credits 50 and BIG (400 MVA at R, transfer 0.1) credits 40. With BIG out
    (the largest) 335 -> 3.35 holds, but with SMALL out 325 -> 3.25 does not: not reachable.
    """
    units = [
        Unit("PV1", "pv", "W", 100.0),
        Unit("SMALL", "bess", "W", 50.0),
        Unit("BIG", "bess", "R", 400.0),
    ]
    strength = {
        "W": BusStrength(285.0, 0.0),
        "R": BusStrength(5000.0, 0.0),
        "P": BusStrength(5000.0, 0.0),
    }
    fake = FakeRerun(
        units, {b: x.sk_mva for b, x in strength.items()}, transfer={"W": {"R": 0.1}}
    )
    prop = propose(units, strength, poc="P", rerun=fake)
    r = _rows(prop)
    assert prop.escr_eff["W"] == pytest.approx(3.75)
    assert not prop.reachable and CS.NOTE_UNREACHABLE in r.loc["PV1", "note"]
    assert frozenset({"BIG"}) in {
        frozenset(c) for c in fake.calls
    }  # the SMALL-out case was solved


def test_exactly_at_the_target_is_done_and_not_near_edge():
    """
    GK A N2: a bus at exactly ESCR_TARGET is moderate and clear of the edge; a weak bus whose
    ESCR_eff lands exactly on the target is met (P = 128 keeps the float products exact).
    """
    assert CS.band(CS.ESCR_TARGET) == ("moderate", False)
    units = [Unit("PV1", "pv", "B", 128.0)]
    r = _rows(
        propose(
            units,
            {"B": BusStrength(CS.ESCR_TARGET * 128.0, 0.0), "P": BusStrength(1e4, 0.0)},
            poc="P",
        )
    )
    assert r.loc["PV1", "band"] == "moderate" and not r.loc["PV1", "near_edge"]
    units += [
        Unit("B1", "bess", "R", 64.0),
        Unit("B2", "bess", "R", 64.0),
        Unit("B3", "bess", "R", 64.0),
    ]
    strength = {
        "B": BusStrength(256.0, 0.0),
        "R": BusStrength(1e4, 0.0),
        "P": BusStrength(1e4, 0.0),
    }

    def rerun(gfm):
        return {"B": CS.ESCR_TARGET * 128.0 if gfm else 256.0, "R": 1e4, "P": 1e4}

    prop = propose(units, strength, poc="P", rerun=rerun)
    assert prop.reachable and prop.escr_eff["B"] == CS.ESCR_TARGET
    assert sorted(prop.poc["gfm_units"]) == ["B1", "B2"]
