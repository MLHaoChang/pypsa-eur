"""
A relay on a transformer is judged on the side it measures at (E2-24).

Hand oracle: an island of one 12.5 MVA genset at 20 kV behind a cable and a
2 MVA 20/0.4 kV transformer. The fault is at 0.4 kV. In the three-phase case
the low-voltage side carries the whole fault and the high-voltage side the
same times 0.4/20. The minimum voltage factor at 0.4 kV is 0.90. A relay that
sees the fault clears it in 0.12 s, which warms the cable by 0.01 K above its
90 degC; one that does not leaves it at 250 degC. In the one-phase case of a delta-star transformer the
star's side carries the whole earth current and the delta's lines carry none.
"""

import math

import pytest

from gridspine.handoff.emt_workbook import workbook
from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static import island_hours as IH
from gridspine.static import island_sc as ISC
from gridspine.static import island_sc_seq as SEQ
from tests.gridspine.test_campus import t
from tests.gridspine.test_island_relays import feeder

SQ3 = math.sqrt(3.0)
SEES, BLIND = "sees the fault", "protection blind in island"
XK = math.sqrt(0.06**2 - 0.01**2)
C_MIN = 0.90
KT = 0.95 * 1.1 / (1.0 + 0.6 * XK)
#: at 0.4 kV: the corrected transformer, the genset and 1 km of cable
ZT = KT * complex(0.01, XK) * 0.4**2 / 2.0
KG = 1.1 / (1.0 + 0.15 * 0.6)


def z1(degc):
    cable = complex(0.1 * (1 + 0.004 * (degc - 20)), 0.1)
    return ZT + KG * complex(0.07 * 0.15, 0.15) * 0.4**2 / 12.5 + cable * 0.02**2


def spec(
    side=None, vector_group="Dyn5", phase=1.0, earth=1.0, vn_lv=0.4, hv=None, **relay
):
    s = feeder([], genset_at_a=True, b_unit=None)
    c = s["campus"]
    c["buses"]["LV"] = {"vn_kv": 0.4}
    c["transformers"] = {
        "T": {
            "hv_bus": "B",
            "lv_bus": "LV",
            "sn_mva": t(2.0),
            "vn_hv_kv": t(20.0),
            "vn_lv_kv": t(vn_lv),
            "vk_percent": t(6.0),
            "vkr_percent": t(1.0),
            "pfe_kw": t(0.0),
            "i0_percent": t(0.0),
            "vector_group": vector_group,
            "earthing_lv": "solid",
            **({"earthing_hv": hv} if hv else {}),
        }
    }
    r = {
        "name": "R",
        "branch": "T",
        "fault_bus": "LV",
        "timing": "instantaneous",
        "t_min_s": t(0.02),
        **relay,
    }
    if phase:
        r["i_pickup_ka"] = t(phase, "datasheet")
    if earth:
        r["i_pickup_e_ka"] = t(earth, "datasheet")
    if side:
        r["side"] = side
    c["relays"] = [r]
    return s


def phase(s):
    return ISC.relay_check(build_campus(s)).iloc[0]


def earth(s):
    return SEQ.earth_fault_relay_check(build_campus(s)).iloc[0]


def test_the_phase_current_is_the_one_on_the_stated_side():
    warm, hot = (C_MIN * 0.4 / SQ3 / abs(z1(degc)) for degc in (90, 250))
    assert hot < 0.9996 * warm
    lv, hv = phase(spec("lv")), phase(spec("hv"))
    assert lv.initial_ka == pytest.approx(warm, rel=1e-6)
    assert hv.initial_ka == pytest.approx(hot * 0.4 / 20.0, rel=1e-9)
    assert (lv.side, hv.side) == ("lv", "hv")
    # both pickups are 1 kA: enough at 0.4 kV, far too little at 20 kV
    assert lv.verdict == SEES
    assert hv.verdict == BLIND and "(at the relay's 20 kV)" in hv.detail


@pytest.mark.parametrize("side", ["hv", "lv"])
def test_nothing_bypasses_the_relay_and_both_sides_give_one_grid_to_island_ratio(side):
    r = phase(spec(side))
    assert r.bypass_ka == pytest.approx(0.0, abs=1e-9)
    assert r.grid_to_island == pytest.approx(
        r.grid_ikss_max_ka / r.fault_total_ka, rel=1e-9
    )
    assert 1.0 < r.grid_to_island < 3.0


def test_a_blind_relay_at_low_voltage_names_the_current_at_its_own_side():
    r = phase(spec("lv", phase=1000.0))
    assert r.verdict == BLIND
    assert f"drives only {r.fault_total_ka:.3f} kA into the fault, against" in r.detail


def test_the_lines_of_a_delta_carry_no_earth_current():
    lv, hv = earth(spec("lv")), earth(spec("hv"))
    whole = SQ3 * C_MIN * 0.4 / abs(2 * z1(90) + ZT)
    assert lv.fault_e_ka == pytest.approx(whole, rel=1e-6)
    assert lv.relay_e_ka == pytest.approx(whole, rel=1e-6) and lv.verdict == SEQ.SEES_E
    assert hv.relay_e_ka == 0.0 and hv.grid_e_ka == 0.0
    assert hv.verdict == SEQ.BLIND_E


@pytest.mark.parametrize("vn_lv", [0.4, 0.42])
def test_between_two_earthed_stars_the_earth_current_follows_the_rated_ratio(vn_lv):
    # both see the fault, so the cables are equally hot
    kw = {"vector_group": "YNyn0", "hv": "solid", "vn_lv": vn_lv}
    kw |= {"phase": 0.01, "earth": 0.01}
    lv, hv = earth(spec("lv", **kw)), earth(spec("hv", **kw))
    assert lv.relay_e_ka == pytest.approx(lv.fault_e_ka, rel=1e-9)
    assert hv.relay_e_ka == pytest.approx(lv.relay_e_ka * vn_lv / 20.0, rel=1e-9)
    assert phase(spec("hv", **kw)).relay_ka == pytest.approx(
        phase(spec("lv", **kw)).relay_ka * vn_lv / 20.0, rel=1e-9
    )


def test_the_current_at_a_limit_and_with_one_source_out_is_on_the_same_side():
    s = spec("lv", phase=0.01)
    unit = feeder([])["campus"]["units"]["BA"]
    s["campus"]["units"]["BA"] = unit
    camp = build_campus(s)
    lv = ISC.relay_check(camp, sensitivity=[1.0]).iloc[0]
    s["campus"]["relays"][0]["side"] = "hv"
    hv = ISC.relay_check(build_campus(s), sensitivity=[1.0]).iloc[0]
    for col in ("relay_ka", "initial_ka", "relay_n1_ka", "relay_ka_at_1"):
        assert lv[col] == pytest.approx(hv[col] * 50.0, rel=1e-9) and lv[col] > 1.0


def test_without_a_side_the_relay_has_no_current_and_is_not_judged():
    for r, cols in (
        (phase(spec()), ("relay_ka", "initial_ka", "relay_n1_ka", "grid_to_island")),
        (earth(spec()), ("relay_e_ka", "grid_e_ka")),
    ):
        assert (r.verdict, r.detail) == ("not judged", ISC.NO_SIDE)
        assert all(math.isnan(r[c]) for c in cols)


def test_a_relay_that_is_blind_on_both_sides_is_blind_without_a_side():
    r = phase(spec(phase=1000.0))
    assert r.verdict == BLIND and math.isnan(r.relay_ka)
    lv, hv = (phase(spec(x, phase=1000.0)).relay_ka for x in ("lv", "hv"))
    assert (
        f"{hv:.3f} kA at high voltage and {lv:.3f} kA at low voltage, against 1500.000 kA"
        in r.detail
    )
    e = earth(spec(earth=1000.0))
    assert e.verdict == SEQ.BLIND_E and "blind on either side" in e.detail


def test_with_neither_star_earthed_the_earth_check_is_blind_on_both_sides():
    s = spec(vector_group="Yyn0")
    s["campus"]["transformers"]["T"]["vector_group"] = "Yy0"
    del s["campus"]["transformers"]["T"]["earthing_lv"]
    e = earth(s)
    assert e.verdict == SEQ.BLIND_E and e.fault_e_ka == 0.0
    assert e.detail.endswith(SEQ.NO_EARTH)
    s["campus"]["relays"][0]["side"] = "lv"
    assert earth(s).relay_e_ka == 0.0 and earth(s).detail == SEQ.NO_EARTH


@pytest.mark.parametrize("side", ["hv", "lv"])
def test_a_fault_at_high_voltage_fed_from_below(side):
    """The genset is at 0.4 kV; the whole fault at B passes the relay."""
    s = spec(side, phase=0.01, fault_bus="B")
    c = s["campus"]
    c["units"]["G"]["bus"] = "LV"
    r = phase(s)
    f = 50.0 if side == "lv" else 1.0
    assert (
        r.relay_ka == pytest.approx(r.fault_total_ka * f, rel=1e-9) and r.relay_ka > 0
    )
    assert r.verdict == SEES and r.bypass_ka == pytest.approx(0.0, abs=1e-9)
    # the delta passes nothing to the fault at B, and nothing else there is earthed
    assert earth(s).relay_e_ka == 0.0


def test_without_a_side_no_column_and_no_word_gives_a_current_away():
    s = spec()
    twin = dict(s["campus"]["transformers"]["T"])
    s["campus"]["transformers"]["T2"] = (
        twin  # a loop: the direction is not judged either
    )
    r = ISC.relay_check(build_campus(s), sensitivity=[1.0]).iloc[0]
    assert math.isnan(r["relay_ka_at_1"])
    assert r.detail == ISC.NO_SIDE


def test_the_tables_and_the_emt_workbook_name_the_side():
    assert "side" in IH.RELAY_COLUMNS and "side" in IH.EARTH_RELAY_COLUMNS
    s = spec("lv")
    s["campus"]["relays"] += [
        {**spec()["campus"]["relays"][0], "name": "R2"},
        {**spec(branch="F1", fault_bus="B")["campus"]["relays"][0], "name": "R3"},
    ]
    sheet = workbook(build_campus(s))[0]["protection_relays"].set_index("element")
    assert sheet["side"].to_dict() == {"R": "lv", "R2": "not stated", "R3": ""}
    s["campus"]["relays"] = s["campus"]["relays"][2:]
    assert "side" not in workbook(build_campus(s))[0]["protection_relays"]


def test_a_relay_without_a_side_is_listed_and_not_called_blind():
    camp = build_campus(spec())
    key = {"period": 0, "hour": 3, "case": "steady"}
    frames = {
        name: IH.pd.DataFrame(columns=list(cols)).astype(
            {"viable": bool, "gate_ok": bool} if name == "flow" else {}
        )
        for name, cols in IH.TABLES
    }
    for name, df in (
        ("relays", ISC.relay_check(camp)),
        ("earth_relays", SEQ.earth_fault_relay_check(camp)),
    ):
        frames[name] = df.assign(**key)
    out = IH.summary(IH.IslandStatic(**frames), [])
    assert out["blind_relay_hours"] == out["blind_earth_relay_hours"] == []
    assert out["not_determinable_hours"] == []
    assert out["not_judged_relay_hours"] == [[0, 3, "steady", "R"]]
    assert "not_judged_relay_hours" in IH.SUMMARY_KEYS
    frames["relays"] = frames["relays"].iloc[:0]  # an earth relay alone is listed too
    alone = IH.summary(IH.IslandStatic(**frames), [])
    assert alone["not_judged_relay_hours"] == [[0, 3, "steady", "R"]]


def test_an_aggregated_plant_keeps_its_relays_side():
    from gridspine.ingest import aggregate

    c = {**spec("lv")["campus"]}
    notes = []
    aggregate._drop_dangling(c, set(), {"F2"}, notes)
    assert c["relays"][0]["side"] == "lv" and not any("relay" in n for n in notes)


def test_the_side_is_kept_and_a_wrong_one_is_refused():
    assert build_campus(spec("lv")).relays.at[0, "side"] == "lv"
    with pytest.raises(ContractError, match=r"relays\.R\.side is 'LV'"):
        build_campus(spec("LV"))
    with pytest.raises(
        ContractError, match="for a relay on a transformer; F1 is a cable"
    ):
        build_campus(spec("lv", branch="F1", fault_bus="B"))


def test_a_relay_on_a_cable_needs_no_side():
    s = spec(phase=0.01, branch="F1", fault_bus="B")
    assert phase(s).verdict == SEES
    assert "side" not in s["campus"]["relays"][0]


def test_each_side_is_judged_with_the_cables_as_hot_as_it_leaves_them():
    """
    The low side's relay sees the fault and clears it; that must not cool
    the cable in the high side's answer, nor the other way round.
    """
    lv, hv = phase(spec("lv", phase=20.2)), phase(spec("hv", phase=0.405))
    assert lv.verdict == SEES and hv.verdict == SEES
    # 0.6085 kA at 250 degC, 0.6089 kA at 90 degC: between them only the current when it clears tells
    need = (hv.relay_ka + phase(spec("hv", phase=1000.0)).relay_ka) / 2 / 1.5
    assert phase(spec(phase=need)).verdict == "not judged"
    assert phase(spec("hv", phase=need)).verdict == SEES
    unseen = phase(spec(phase=1000.0))
    assert unseen.cleared_ka == pytest.approx(lv.relay_ka, rel=1e-9)
