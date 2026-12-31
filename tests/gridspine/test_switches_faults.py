"""
Fault levels of a campus with switches, in every position the interlocks allow
(``campus_sc.position_fault_levels``), and what a closed switch carries.
"""

import json
import math

import pandapower.shortcircuit as sc
import pytest

from gridspine.schema.contracts import ContractError
from gridspine.static import campus_sc as CS
from gridspine.static.campus_sc import campus_fault_levels, position_fault_levels
from tests.gridspine.test_campus import t
from tests.gridspine.test_switches_campus import _campus, coupler, transfer_campus

F = CS.PEAK_FACTOR[50]


def boards(
    n=2,
    rated=None,
    normal="open",
    vk=(12.0, 12.0),
    interlock=None,
    switch=None,
    motors=0.0,
):
    """
    Boards M1..Mn at 20 kV, a 40 MVA transformer on M1 and M2; BC joins M1 and
    M2. ``motors``: the kW each load states in all, None for not stated.
    """
    trafo = lambda lv, v: {  # noqa: E731
        "hv_bus": "PCC", "lv_bus": lv, "sn_mva": t(40.0), "vn_hv_kv": t(110.0), "vn_lv_kv": t(20.0),
        "vk_percent": t(v), "vkr_percent": t(0.4), "pfe_kw": t(20.0), "i0_percent": t(0.1)}  # fmt: skip
    names = [f"M{i}" for i in range(1, n + 1)]
    c = {
        "name": "MILL",
        "f_hz": 50,
        "pcc": {
            "bus": "PCC",
            "vn_kv": 110.0,
            "vm_pu": t(1.0),
            "sk_max_mva": t(3000.0),
            "sk_min_mva": t(2000.0),
            "rx_max": t(0.1),
            "rx_min": t(0.1),
        },  # fmt: skip
        "buses": {
            b: {"vn_kv": 20.0, **({"ik_rated_ka": t(rated)} if rated else {})}
            for b in names
        },
        "transformers": {"TA": trafo("M1", vk[0]), "TB": trafo("M2", vk[1])},
        "units": {
            f"L{b}": {
                "kind": "load",
                "bus": b,
                "p_mw": t(5.0),
                "pf": t(0.95),
                **({} if motors is None else {"motors_total_kw": t(motors)}),
            }
            for b in names
        },
        "switches": {
            "BC": coupler(
                from_bus="M1", to_bus="M2", normal_position=normal, **(switch or {})
            )
        },
    }
    if interlock:
        c["interlocks"] = {
            "MAIN-TIE": {"members": ["TA", "TB", "BC"], "max_closed": interlock}
        }
    return {"campus": c}


def genset(bus, p=20.0):
    return {
        "kind": "genset",
        "bus": bus,
        "p_mw": t(p),
        "s_mva": t(1.25 * p),
        "xd_pp": t(0.15),
        "rx_sc": t(0.07),
    }


def converter(bus, p=20.0):
    return {
        "kind": "pv",
        "bus": bus,
        "p_mw": t(p),
        "s_mva": t(p),
        "k_sc": t(1.2),
        "rx_sc": t(0.1),
    }


def levels(spec):
    campus = _campus(spec)
    return position_fault_levels(campus, set(campus.units.index))


def bus(found, name="M1"):
    return found.buses.set_index("bus").loc[name]


def switch(found, name="BC"):
    return found.switches.set_index("switch").loc[name]


# --------------------------------------------------------------------------
# one position


def test_the_level_of_one_transformer_and_of_two_by_hand():
    """Z = 1.1 (Q + K_T T); two transformers in parallel halve the second part."""
    q = 1.1 * 20.0**2 / 3000.0
    rx = 0.1
    z_q = complex(rx, 1.0) * q / math.hypot(rx, 1.0)
    z_t = complex(0.004, math.sqrt(0.12**2 - 0.004**2)) * 20.0**2 / 40.0
    k_t = 0.95 * 1.1 / (1.0 + 0.6 * z_t.imag * 40.0 / 20.0**2)
    want = {"open": z_q + k_t * z_t, "closed": z_q + k_t * z_t / 2.0}
    for normal, z in want.items():
        campus = _campus(boards(normal=normal))
        found = campus_fault_levels(campus, set()).set_index("bus")
        ka = 1.1 * 20.0 / math.sqrt(3.0) / abs(z)
        assert found.at["M1", "ikss_max_ka"] == pytest.approx(ka, rel=2e-3)


def test_a_bus_without_supply_has_no_figure_even_with_a_machine_on_it():
    spec = transfer_campus("open")
    spec["campus"]["units"]["G4"] = genset("MV4", 2.0)
    campus = _campus(spec)
    row = campus_fault_levels(campus, {"G4"}).set_index("bus").loc["MV4"]
    assert row[["ikss_max_ka", "ip_max_ka", "ikss_min_ka"]].isna().all()
    assert (row["adequate"], row["detail"]) == (None, CS.NO_SUPPLY)


def test_the_island_calculation_still_refuses_switches():
    with pytest.raises(ContractError, match="does not support switches yet"):
        campus_fault_levels(_campus(boards()), set(), island=True)


# --------------------------------------------------------------------------
# every position


def test_the_highest_position_is_named_and_judged():
    """Each board is within 12 kA with the coupler open and above it once it closes."""
    row = bus(levels(boards(rated=12.0)))
    closed = (
        campus_fault_levels(_campus(boards(normal="closed")), set())
        .set_index("bus")
        .loc["M1"]
    )
    assert row["ikss_max_ka"] == pytest.approx(closed["ikss_max_ka"], rel=1e-9)
    assert (json.loads(row["moved"]), row["out"], row["adequate"]) == (
        {"BC": "closed"},
        None,
        False,
    )
    # the text is that of the position named, not of the normal one, which is within the rating
    assert "above the" in row["detail"] and "within" not in row["detail"]
    assert bus(levels(boards(rated=40.0)))["adequate"] == True  # noqa: E712


def test_the_minimum_is_that_of_the_normal_position():
    normal = campus_fault_levels(_campus(boards()), set()).set_index("bus").loc["M1"]
    row = bus(levels(boards()))
    assert row["ikss_min_ka"] == pytest.approx(normal["ikss_min_ka"], rel=1e-12)
    # 2000 MVA and c = 1.0 against 3000 MVA and c = 1.1, behind the same transformer
    assert 0.8 < normal["ikss_min_ka"] / normal["ikss_max_ka"] < 0.95


def main_tie_main(rated):
    """Machines on both boards; the interlock allows two of TA, TB and BC."""
    spec = boards(rated=rated, interlock=2)
    spec["campus"]["units"] |= {"G1": genset("M1"), "G2": genset("M2")}
    return spec


def test_a_position_that_needs_a_transformer_out_counts_with_that_transformer_out():
    found = levels(main_tie_main(None))
    assert [(json.loads(m), o) for m, o in found.positions[["moved", "out"]].drop_duplicates().to_numpy()] == [
        ({}, None), ({"BC": "closed"}, "TA"), ({"BC": "closed"}, "TB")]  # fmt: skip
    row, at = (
        bus(found),
        found.positions.query("bus == 'M1'").set_index("out", append=True),
    )
    normal, with_ta_out = at["ikss_max_ka"].iloc[0], at["ikss_max_ka"].iloc[1]
    assert normal < with_ta_out == row["ikss_max_ka"]
    # with TA really out: one transformer and both machines, below what all three sources would give
    one = main_tie_main(None)
    del one["campus"]["transformers"]["TA"], one["campus"]["interlocks"]
    one["campus"]["switches"]["BC"]["normal_position"] = "closed"
    campus = _campus(one)
    alone = (
        campus_fault_levels(campus, set(campus.units.index))
        .set_index("bus")
        .at["M1", "ikss_max_ka"]
    )
    assert with_ta_out == pytest.approx(alone, rel=1e-9)
    rating = (normal + with_ta_out) / 2
    judged = bus(levels(main_tie_main(rating)))
    assert (judged["adequate"], judged["out"]) == (False, "TA")


@pytest.mark.parametrize("peak, judged", [(12.0, {"BC": "closed"}), (10.5, {})])
def test_figures_of_two_positions_are_judged_like_each_position(
    monkeypatch, peak, judged
):
    """
    The highest Ik'' and the highest peak may come from two positions; the
    one that uses more of a rating is judged.
    """
    real = CS.campus_fault_levels

    def fake(campus, installed, **kw):
        found = real(campus, installed, **kw)
        closed = bool(campus.net.switch["closed"].iloc[0])
        found[["ikss_max_ka", "ip_max_ka"]] = found[
            ["ikss_max_high_ka", "ip_max_high_ka"]
        ] = (10.0, peak * F) if closed else (11.0, 11.0)
        return found

    monkeypatch.setattr(CS, "campus_fault_levels", fake)
    row = bus(levels(boards()))
    assert tuple(row[["ikss_max_ka", "ip_max_ka"]]) == (11.0, peak * F)
    assert json.loads(row["moved"]) == judged


def test_a_bus_counts_only_where_it_has_supply(monkeypatch):
    spec = transfer_campus("open")
    c = spec["campus"]
    c["buses"]["MV4"]["ik_rated_ka"] = t(25.0)
    c["units"]["G4"] = genset("MV4", 2.0)
    for unit in c["units"].values():
        if unit["kind"] == "load":
            unit["motors_total_kw"] = t(0.0)
    row = bus(
        levels(spec), "MV4"
    )  # MV2 or MV3 feeds it in other positions: those count
    assert row["adequate"] == True and row["ikss_max_ka"] > 0  # noqa: E712
    assert json.loads(row["moved"])["TS-123456789"] in ("MV2", "MV3")
    monkeypatch.setattr(
        CS, "MAX_FAULT_POSITIONS", 1
    )  # only the normal position, without supply
    row = bus(levels(spec), "MV4")
    assert row["adequate"] is None and math.isnan(row["ikss_max_ka"])
    assert row["detail"] == CS.NO_SUPPLY_ANYWHERE + CS.OWN_NOT_CALCULATED
    c["units"].pop("G4")
    assert bus(levels(spec), "MV4")["detail"] == CS.NO_SUPPLY_ANYWHERE


# --------------------------------------------------------------------------
# more positions than are calculated


def many(n):
    """``n`` independent ties beside the coupler: 2 ** (n + 1) positions."""
    spec = boards(n=n + 2, rated=40.0)
    for i in range(3, n + 3):
        spec["campus"]["switches"][f"T{i}"] = {
            "kind": "tie", "from_bus": "M1", "to_bus": f"M{i}", "normal_position": "closed"}  # fmt: skip
    return spec


def test_all_positions_up_to_the_limit_and_one_operation_above_it(monkeypatch):
    monkeypatch.setattr(CS, "MAX_FAULT_POSITIONS", 8)
    row = bus(levels(many(2)))
    assert (row["positions"], row["positions_total"], row["adequate"]) == (8, 8, True)
    monkeypatch.setattr(CS, "MAX_FAULT_POSITIONS", 7)
    row = bus(levels(many(2)))
    assert (row["positions"], row["positions_total"], row["adequate"]) == (4, 8, None)
    assert row["detail"] == "Not judged: 4 of 8 switch positions are not calculated"
    spec = many(2)
    spec["campus"]["buses"]["M1"].pop("ik_rated_ka")
    assert bus(levels(spec))["detail"] == "no switchgear rating given"
    spec = many(2)
    spec["campus"]["buses"]["M1"]["ik_rated_ka"] = t(5.0)
    assert bus(levels(spec))["adequate"] == False  # over in one position stays over


def test_more_positions_than_can_be_listed_do_not_stop_the_study(monkeypatch):
    monkeypatch.setattr(CS, "MAX_FAULT_POSITIONS", 8)
    monkeypatch.setattr("gridspine.schema.switches.MAX_POSITIONS", 9)
    monkeypatch.setattr("gridspine.schema.switches.MAX_TRIED", 9)
    row = bus(levels(many(3)))
    assert (row["positions"], row["positions_total"], row["adequate"]) == (
        5,
        None,
        None,
    )
    assert "too many to list" in row["detail"]


# --------------------------------------------------------------------------
# what a closed switch carries


def test_the_full_fault_current_within_the_rating_needs_no_share(monkeypatch):
    monkeypatch.setattr(CS, "_shares", lambda *a: pytest.fail("not needed"))
    row = switch(levels(boards(switch={"ik_rated_ka": t(40.0)})))
    assert (row["basis"], row["adequate"]) == ("bus", True)


def test_the_share_of_a_coupler_between_two_equal_transformers_by_hand():
    """Each side feeds half of the fault current, whichever side it is on."""
    spec = boards(normal="closed", switch={"ik_rated_ka": t(12.0)})
    full = (
        campus_fault_levels(_campus(spec), set())
        .set_index("bus")
        .at["M1", "ikss_max_ka"]
    )
    assert full > 12.0
    assert CS._shares(_campus(spec), set())["BC"][0] == pytest.approx(
        full / 2, rel=1e-3
    )
    row = switch(levels(spec))
    assert row["adequate"] == True and full / 2 < row["ikss_max_ka"] < 12.0  # noqa: E712
    assert (
        switch(levels(boards(switch={"ik_rated_ka": t(full / 2 * 0.99)})))["adequate"]
        == False
    )  # noqa: E712


def test_the_larger_side_counts_with_unequal_transformers():
    """Behind a common grid the shares are as the admittances of the two transformers."""
    spec = boards(normal="closed", vk=(12.0, 6.0), switch={"ik_rated_ka": t(17.0)})
    full = (
        campus_fault_levels(_campus(spec), set())
        .set_index("bus")
        .at["M1", "ikss_max_ka"]
    )
    corrected = [v / (1 + 0.6 * v / 100) for v in (12.0, 6.0)]
    want = full * corrected[0] / sum(corrected)
    assert CS._shares(_campus(spec), set())["BC"][0] == pytest.approx(want, rel=5e-3)
    # the most it carries comes with TA out: all that TB feeds into M1
    row = switch(levels(spec))
    assert (row["out"], row["moved"]) == ("TA", "{}") and row["ikss_max_ka"] > want


def test_the_share_equals_a_very_short_line_in_place_of_the_switch():
    """A machine and a converter on one side, by the other way to model it."""
    spec = boards(normal="closed", switch={"ik_rated_ka": t(14.0)})
    spec["campus"]["units"] |= {"G2": genset("M2"), "PV2": converter("M2")}
    row = switch(levels(spec))
    spec["campus"]["switches"] = {}
    spec["campus"]["cables"] = {"BC": {"from_bus": "M1", "to_bus": "M2", "length_km": t(0.001),
        "r_ohm_per_km": t(1e-3), "x_ohm_per_km": t(1e-3), "c_nf_per_km": t(0.0), "max_i_ka": t(5.0)}}  # fmt: skip
    net = CS.machine_net(_campus(spec), {"G2", "PV2"})
    sc.calc_sc(net, case="max", ip=True, branch_results=True, return_all_currents=True)
    assert row["basis"] == "share"
    assert row["ikss_max_ka"] == pytest.approx(
        net.res_line_sc["ikss_ka"].max(), rel=2e-3
    )


def test_a_side_with_only_converters_feeds_what_they_feed():
    spec = boards(normal="closed", switch={"ik_rated_ka": t(0.5)})
    c = spec["campus"]
    del c["transformers"]["TB"]
    c["units"]["PV2"] = converter("M2")
    row = switch(levels(spec))
    full = (
        campus_fault_levels(_campus(spec), {"PV2"})
        .set_index("bus")
        .at["M1", "ikss_max_ka"]
    )
    one = 1.2 * 20.0 / (math.sqrt(3.0) * 20.0)
    assert row["adequate"] == False  # noqa: E712
    # a fault on M2: everything but the converters comes through the switch
    assert row["ikss_max_ka"] == pytest.approx(full - one, rel=0.02)


def second_coupler():
    spec = boards(normal="closed", switch={"ik_rated_ka": t(12.0)})
    spec["campus"]["switches"]["BC2"] = coupler(
        from_bus="M1", to_bus="M2", normal_position="closed"
    )
    return spec


def third_board():
    spec = boards(n=3, normal="closed", switch={"ik_rated_ka": t(12.0)})
    for name, b in (("T1", "M1"), ("T2", "M2")):
        spec["campus"]["switches"][name] = coupler(
            from_bus=b, to_bus="M3", normal_position="closed"
        )
    return spec


@pytest.mark.parametrize("make", [second_coupler, third_board])
def test_beside_another_closed_way_the_full_fault_current_counts(make):
    """Pandapower gives 0 kA there, which would pass."""
    spec = make()
    full = (
        campus_fault_levels(_campus(spec), set())
        .set_index("bus")
        .at["M1", "ikss_max_ka"]
    )
    row = switch(levels(spec))
    assert (row["basis"], row["adequate"]) == ("share_unknown", False)
    assert row["ikss_max_ka"] == pytest.approx(full, rel=1e-9)
    assert json.loads(row["moved"]) == {}


def test_no_share_is_read_beside_another_closed_way_even_when_it_adds_up(monkeypatch):
    real = CS.VF.calc_sc

    def adds_up(net, **kw):
        real(net, **kw)
        if kw.get("branch_results"):
            net.res_switch_sc["ikss_ka"] = float(net.res_bus_sc["ikss_ka"].iloc[1]) / 2
            net.res_switch_sc["ip_ka"] = 1.0

    monkeypatch.setattr(CS.VF, "calc_sc", adds_up)
    assert CS._shares(_campus(boards(normal="closed")), set())
    assert CS._shares(_campus(second_coupler()), set()) == {}


def test_two_switches_in_series_carry_the_same():
    spec = boards(n=3, normal="closed")
    c = spec["campus"]
    c["switches"]["BC"]["to_bus"] = "M3"
    c["switches"]["T2"] = coupler(from_bus="M3", to_bus="M2", normal_position="closed")
    campus = _campus(spec)
    full = campus_fault_levels(campus, set()).set_index("bus").at["M3", "ikss_max_ka"]
    found = CS._shares(campus, set())
    assert found["BC"] == pytest.approx(found["T2"], rel=1e-3)
    assert found["BC"][0] == pytest.approx(full / 2, rel=1e-3)


@pytest.mark.parametrize("wrong", [0.0, math.nan, 0.97])
def test_shares_that_do_not_add_up_are_not_used(monkeypatch, wrong):
    real = CS.VF.calc_sc

    def spoiled(net, **kw):
        real(net, **kw)
        if kw.get("branch_results"):
            net.res_switch_sc["ikss_ka"] *= wrong

    monkeypatch.setattr(CS.VF, "calc_sc", spoiled)
    row = switch(levels(boards(normal="closed", switch={"ik_rated_ka": t(12.0)})))
    assert (row["basis"], row["adequate"]) == ("share_unknown", False)


def test_the_share_is_judged_on_its_peak_too(monkeypatch):
    monkeypatch.setattr(CS, "_shares", lambda *a, **k: {"BC": (5.0, 12.0 * F * 1.01)})
    assert (
        switch(levels(boards(normal="closed", switch={"ik_rated_ka": t(12.0)})))[
            "adequate"
        ]
        == False
    )  # noqa: E712


def test_a_switch_without_a_rating_or_never_closed_is_not_judged():
    row = switch(levels(boards()))
    assert not row["not_decided"]
    assert (row["adequate"], row["basis"]) == (None, "bus") and math.isnan(
        row["rated_ka"]
    )
    spec = boards(switch={"ik_rated_ka": t(12.0)})
    spec["campus"]["interlocks"] = {
        "A": {"members": ["TA", "BC"], "max_closed": 1}, "B": {"members": ["TB", "BC"], "max_closed": 1}}  # fmt: skip
    row = switch(levels(spec))
    assert (row["adequate"], row["basis"], row["rated_ka"]) == (
        None,
        "not_closed",
        12.0,
    )
    assert math.isnan(row["ikss_max_ka"])


def weak(rated):
    """
    Two transformers behind a weak grid, the coupler closed: with one out,
    the grid feeds more through the other one and through the coupler.
    """
    spec = boards(normal="closed", switch={"ik_rated_ka": t(rated)})
    spec["campus"]["pcc"] |= {"sk_max_mva": t(500.0), "sk_min_mva": t(400.0)}
    return position_fault_levels(_campus(spec), set())


def test_a_switch_that_passes_on_its_share_is_judged_with_each_transformer_out():
    row = weak(5.27).switches.iloc[0]
    assert row["adequate"] == False  # noqa: E712
    assert row["out"] in ("TA", "TB") and row["ikss_max_ka"] == pytest.approx(
        6.20, abs=0.01
    )
    assert row["moved"] == "{}"
    # enough for the most it carries, and still less than the bus has
    row = weak(6.5).switches.iloc[0]
    assert row["adequate"] == True  # noqa: E712
    assert row["ikss_max_ka"] == pytest.approx(6.20, abs=0.01)


def test_without_room_for_the_outages_a_share_does_not_pass(monkeypatch):
    levels = weak(6.5)
    ways = int(levels.buses["positions"].iloc[0])
    monkeypatch.setattr(CS, "MAX_FAULT_POSITIONS", ways + 2)
    assert weak(6.5).switches.iloc[0]["adequate"]
    monkeypatch.setattr(CS, "MAX_FAULT_POSITIONS", ways + 1)
    assert weak(6.5).switches.iloc[0]["adequate"] is None
    # a switch that takes the full fault current needs none of them
    monkeypatch.setattr(CS, "MAX_FAULT_POSITIONS", ways)
    assert weak(25.0).switches.iloc[0]["adequate"]


@pytest.mark.parametrize("rated, before, after", [(25.0, True, None), (8.0, False, False)])  # fmt: skip
def test_a_switch_over_its_rating_stays_so_when_positions_are_left_out(
    monkeypatch, rated, before, after
):
    spec = many(2)
    spec["campus"]["switches"]["BC"]["ik_rated_ka"] = t(rated)
    whole = switch(levels(spec))
    monkeypatch.setattr(CS, "MAX_FAULT_POSITIONS", 7)
    some = switch(levels(spec))
    assert (whole["adequate"], some["adequate"]) == (before, after)
    assert some["ikss_max_ka"] == pytest.approx(whole["ikss_max_ka"])


def test_only_the_normal_position_has_a_minimum():
    campus = _campus(boards())
    assert campus_fault_levels(campus, set())["ikss_min_ka"].gt(0).all()
    assert campus_fault_levels(campus, set(), minimum=False)["ikss_min_ka"].isna().all()


def test_a_switch_closed_between_two_buses_without_supply_has_no_figure():
    """M3 and M4 hang on M1 by an open switch, and are joined by a closed one."""
    spec = boards(4, rated=25.0)
    c = spec["campus"]
    for name, a, b, at in (("S13", "M1", "M3", "open"), ("S34", "M3", "M4", "closed")):
        c["switches"][name] = {**c["switches"]["BC"], "from_bus": a, "to_bus": b, "normal_position": at,
                               "ik_rated_ka": t(25.0)}  # fmt: skip
    campus = _campus(spec)
    found = campus_fault_levels(campus, set())
    rows = CS._switch_rows(campus, set(), found, 50)
    assert "S34" not in {r["switch"] for r in rows}
    # in the position with S13 closed it has one
    assert switch(levels(spec), "S34")["ikss_max_ka"] > 0


# --------------------------------------------------------------------------
# motors: a low and a high end in every position (MOTOR-RANGE-1)


def needs(row):
    """The rating a row needs, by Ik'' and peak: with the stated motors, and with the whole load as motors."""
    return tuple(
        CS._utilisation(row[f"ikss_max{end}"], row[f"ip_max{end}"], 50)
        for end in ("_ka", "_high_ka")
    )


def ends(found, moved):
    """What M1 needs in one position."""
    return needs(found.positions.query("bus == 'M1' and moved == @moved").iloc[0])


CLOSED = '{"BC": "closed"}'


def test_a_board_is_judged_at_both_ends_in_the_position_that_decides():
    plain = levels(boards(motors=None))
    apart, together = ends(plain, "{}"), ends(plain, CLOSED)
    assert apart[0] < apart[1] < together[0] < together[1]
    assert needs(bus(plain)) == together
    for rating, want in (
        (together[0] * 0.99, False),
        (sum(together) / 2, None),
        (together[1] * 1.01, True),
    ):
        row = bus(levels(boards(motors=None, rated=rating)))
        assert (row["adequate"], row["moved"]) == (want, CLOSED)
        assert row["detail"].startswith(CS.NOT_DECIDED) == (want is None)


def test_the_high_end_may_decide_in_another_position_than_the_low_end(monkeypatch):
    """Low end highest with the coupler open, high end with it closed: the board is not decided."""
    real = CS.campus_fault_levels

    def fake(campus, installed, **kw):
        found = real(campus, installed, **kw)
        closed = bool(campus.net.switch["closed"].iloc[0])
        low, high = (10.0, 13.0) if closed else (11.0, 11.5)
        found[["ikss_max_ka", "ip_max_ka"]] = low
        found[["ikss_max_high_ka", "ip_max_high_ka"]] = high
        for i in found.index[found["rated_ka"].notna()]:
            verdict = CS.judge_range(
                (low, low), (high, high), found.at[i, "rated_ka"], 50
            )
            found.at[i, "adequate"], found.at[i, "detail"] = verdict
        return found

    monkeypatch.setattr(CS, "campus_fault_levels", fake)
    row = bus(levels(boards(motors=None, rated=12.0)))
    assert row["adequate"] is None and row["moved"] == CLOSED
    assert tuple(row[["ikss_max_ka", "ikss_max_high_ka"]]) == (11.0, 13.0)
    # over the rating with the stated motors: that position decides
    row = bus(levels(boards(motors=None, rated=10.5)))
    assert (row["adequate"], row["moved"]) == (False, "{}")


def test_a_board_without_supply_has_no_high_end_either():
    """A machine on it, which nobody runs alone here, would give it a figure."""
    spec = transfer_campus("open")
    spec["campus"]["units"]["G4"] = genset("MV4", 2.0)
    campus = _campus(spec)
    found = campus_fault_levels(campus, set(campus.units.index))
    row = found.set_index("bus").loc["MV4"]
    assert row["detail"] == CS.NO_SUPPLY
    ends = ["ikss_max_ka", "ip_max_ka", "ikss_max_high_ka", "ip_max_high_ka"]
    assert row[ends].isna().all()


def test_a_switch_is_judged_at_both_ends_on_its_own_share():
    """The board of the coupler is over the rating, its share within it with the stated motors only."""

    def coupled(rating):
        campus = _campus(
            boards(motors=None, normal="closed", switch={"ik_rated_ka": t(rating)})
        )
        there = set(campus.units.index)
        found = campus_fault_levels(campus, there)
        return CS._switch_rows(campus, there, found, 50)[0]

    full, (low, high) = needs(coupled(100.0)), needs(coupled(12.0))
    assert low < high < full[0]
    # by hand: each side brings its transformer and its own load's motors, so half of the board
    assert (low, high) == pytest.approx((full[0] / 2, full[1] / 2), rel=1e-3)
    row = coupled((low + high) / 2)
    assert (row["basis"], row["adequate"], row["not_decided"]) == ("share", None, True)
    assert needs(row) == (low, high)
    assert row["utilisation"] == pytest.approx(high / ((low + high) / 2))
    row = coupled(high * 1.01)
    assert (row["adequate"], row["not_decided"]) == (True, False)
    row = coupled(low * 0.99)
    assert (row["adequate"], row["not_decided"]) == (False, False)


def test_a_switch_between_both_ends_is_also_calculated_with_each_element_out():
    """Not decided with both transformers; with one out the stated motors alone are too much."""

    def coupled(rating):
        spec = boards(motors=None, normal="closed", switch={"ik_rated_ka": t(rating)})
        spec["campus"]["pcc"] |= {"sk_max_mva": t(500.0), "sk_min_mva": t(400.0)}
        campus = _campus(spec)
        there = set(campus.units.index)
        found = campus_fault_levels(campus, there)
        normal = CS._switch_rows(campus, there, found, 50)[0]
        return normal, switch(position_fault_levels(campus, there))

    low, _ = needs(coupled(8.0)[0])
    normal, row = coupled(low * 1.02)
    assert normal["not_decided"] and row["adequate"] == False  # noqa: E712
    assert row["out"] in ("TA", "TB")


def test_a_switch_between_both_ends_is_not_judged_while_positions_are_missing(
    monkeypatch,
):
    spec = many(3)
    for unit in spec["campus"]["units"].values():
        del unit["motors_total_kw"]
    rating = sum(needs(bus(levels(spec)))) / 2
    spec["campus"]["switches"]["T3"]["ik_rated_ka"] = t(rating)
    monkeypatch.setattr(CS, "_shares", lambda *a, **k: {})
    row = levels(spec).switches.set_index("switch").loc["T3"]
    assert (row["basis"], row["adequate"], row["not_decided"]) == (
        "share_unknown",
        None,
        True,
    )
    monkeypatch.setattr(CS, "MAX_FAULT_POSITIONS", 8)
    row = levels(spec).switches.set_index("switch").loc["T3"]
    assert (row["adequate"], row["not_decided"]) == (None, False)


def test_a_switch_is_named_in_the_position_with_the_highest_high_end(monkeypatch):
    """Within the rating with the stated motors in both positions, above it with all of them in one."""

    def fake(campus, installed, found, f_hz):
        closed = bool(campus.net.switch["closed"].iloc[0])
        low, high = (10.0, 13.0) if closed else (11.0, 11.5)
        return [
            {
                "switch": "BC",
                "basis": "bus",
                "ikss_max_ka": low,
                "ip_max_ka": low,
                "ikss_max_high_ka": high,
                "ip_max_high_ka": high,
                "adequate": None if closed else True,
                "not_decided": closed,
            }
        ]

    monkeypatch.setattr(CS, "_switch_rows", fake)
    row = switch(levels(boards()))
    assert (row["adequate"], row["not_decided"], row["moved"]) == (None, True, CLOSED)
