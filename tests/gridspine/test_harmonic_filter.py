"""
Harmonic filter design (DC template review 08): a single-tuned filter by
hand, the C-type's zero fundamental loss, the capacitor duty of IEEE 18 /
IEEE 1531, the shifted parallel resonance and the candidate choice.
"""

import math

import numpy as np
import pandapower as pp
import pytest

from gridspine.schema.contracts import ContractError
from gridspine.static import fault_range as fr
from gridspine.static import filter_range as rg
from gridspine.static import harmonic_filter as hf
from gridspine.static import harmonic_scan as hs
from gridspine.static import harmonics as hm

# The hand case: 33 kV, 10 Mvar, tuned at 4.7 for the 5th, Q = 40, 60 Hz.
#   X_C = U^2/Q * h_n^2/(h_n^2 - 1) = 108.9 * 22.09/21.09
#   X_L = X_C / h_n^2;  R = (X_C / h_n) / q
X_C, X_L, R = 114.06358463726886, 5.163584637268848, 0.6067211948790897


def _hand():
    return hf.single_tuned("MV", 33.0, 10.0, 4.7, 40.0, 60.0)


def test_the_single_tuned_filter_matches_the_hand_values():
    f = _hand()
    assert f.x_c == pytest.approx(X_C, rel=1e-12)
    assert f.x_l == pytest.approx(X_L, rel=1e-12)
    assert f.r == pytest.approx(R, rel=1e-12)
    assert f.c_uf == pytest.approx(23.255295660752225, rel=1e-9)  # 1 / (2 pi 60 X_C)
    assert f.l_mh == pytest.approx(13.696833651578476, rel=1e-9)  # X_L / (2 pi 60)
    assert f.v_c1_kv == pytest.approx(
        34.5647226173542, rel=1e-12
    )  # U h_n^2 / (h_n^2 - 1)
    z = f.z(np.array([1.0, 4.7, 5.0]))
    assert z[0].imag == pytest.approx(
        X_L - X_C, rel=1e-12
    )  # -108.9 ohm: 10 Mvar at 33 kV
    assert z[1] == pytest.approx(complex(R, 0.0), abs=1e-9)  # series resonance at h_n
    assert z[2] == pytest.approx(complex(R, 5 * X_L - X_C / 5), rel=1e-12)


def test_the_grid_takes_the_current_divider_share_by_hand():
    f = _hand()
    zs = hf.grid_impedance(np.array([5.0]), 33.0, 500.0)  # j 5 * 33^2/500
    assert zs[0] == pytest.approx(complex(0.0, 10.89), rel=1e-12)
    to_grid, to_filter = hf.divide(f, zs, np.array([5.0]))
    assert to_grid[0] == pytest.approx(
        0.2204300954332745, rel=1e-9
    )  # |Z_f / (Z_f + Z_s)|
    assert to_filter[0] == pytest.approx(
        0.7829774851742571, rel=1e-9
    )  # |Z_s / (Z_f + Z_s)|


def test_the_scan_shows_the_shifted_parallel_resonance_by_hand():
    net = pp.create_empty_network(sn_mva=100.0, f_hz=60.0)
    b = pp.create_bus(net, vn_kv=33.0, name="MV")
    pp.create_ext_grid(
        net, b, s_sc_max_mva=500.0, s_sc_min_mva=500.0, rx_max=0.0, rx_min=0.0
    )
    f = _hand()
    study = hs.impedance_scan(net, b, {"normal": (500.0, 0.0)}, filters=((b, f.z),))
    h_p = math.sqrt(X_C / (X_L + 33.0**2 / 500.0))  # 3.94: below h_n = 4.7
    assert h_p == pytest.approx(3.941654943180059, rel=1e-12)
    res = study.resonance
    assert len(res) == 1 and res.iloc[0]["kind"] == "parallel"
    assert abs(res.iloc[0]["h_r"] - h_p) <= hs.DH
    z5 = study.scan.set_index("h").at[5.0, "z_ohm"]
    assert z5 == pytest.approx(
        abs(1 / (1 / complex(0, 10.89) + 1 / f.z(np.array([5.0]))[0])), rel=1e-9
    )


def test_without_filters_the_scan_is_unchanged():
    net = pp.create_empty_network(sn_mva=100.0, f_hz=60.0)
    b = pp.create_bus(net, vn_kv=33.0, name="MV")
    pp.create_ext_grid(
        net, b, s_sc_max_mva=500.0, s_sc_min_mva=500.0, rx_max=0.0, rx_min=0.0
    )
    z = hs.z_poc(
        net,
        b,
        500.0,
        0.0,
        {},
        hs.switched_shunts(net),
        np.array([1.0, 5.0]),
        case="normal",
    )
    assert z == pytest.approx(
        np.array([10.89j / 5, 10.89j]), rel=1e-12
    )  # c = 1: j h U^2 / S_sc


def test_the_capacitor_duty_matches_ieee_18_by_hand():
    f = _hand()
    i5 = (
        2.0 * 0.7829774851742571 / (math.sqrt(3) * 33.0)
    )  # 2 MVA of 5th, its filter share, kA
    d = hf.duty(f, {5.0: i5})
    # rated at the steady maximum voltage: V_R = 1.05 U X_C / |Z_f(1)|, Q_R = V_R^2 / X_C
    assert d["v_rated_kv"] == pytest.approx(36.292395493497814, rel=1e-9)
    assert d["q_rated_mvar"] == pytest.approx(11.547401169663942, rel=1e-9)
    assert d["v_rms_ratio"] == pytest.approx(1.0004447611547211, rel=1e-9)
    assert d["v_peak_ratio"] == pytest.approx(1.0298281766443664, rel=1e-9)
    assert d["i_rms_ratio"] == pytest.approx(1.0110603360077914, rel=1e-9)
    assert d["kvar_ratio"] == pytest.approx(1.0044486006096376, rel=1e-9)
    assert d["verdict"] == "pass"
    assert d["r_loss_kw"] == pytest.approx(
        62.78856409084804, rel=1e-9
    )  # 3 (I_1^2 + I_5^2) R
    assert d["r_loss_fundamental_kw"] == pytest.approx(
        3 * 0.1836995073786332**2 * R * 1e3, rel=1e-9
    )


@pytest.mark.parametrize(
    "which, limit",
    [
        ("v_rms_ratio", 1.10),
        ("v_peak_ratio", 1.20),
        ("i_rms_ratio", 1.35),
        ("kvar_ratio", 1.35),
    ],
)
def test_each_duty_limit_is_ieee_18s(which, limit):
    assert hf.DUTY_LIMITS[which] == limit


def test_too_much_harmonic_current_fails_the_duty_and_names_the_limit():
    d = hf.duty(_hand(), {5.0: 0.25})  # V_5 / V_1 = (0.25 / 5) / 0.1837
    assert d["verdict"] == "fail"
    assert d["over"] == [
        "v_peak_ratio",
        "i_rms_ratio",
        "kvar_ratio",
    ]  # 1.27, 1.69, 1.37


def test_the_c_type_takes_no_fundamental_loss_and_is_tuned_at_h_n():
    f = hf.c_type("MV", 33.0, 10.0, 2.82, 2.0, 50.0)
    assert f.x_c == pytest.approx(108.9, rel=1e-12)  # the main capacitor carries Q
    assert (
        f.x_c2
        == pytest.approx(f.x_l, rel=1e-12)
        == pytest.approx(108.9 / (2.82**2 - 1), rel=1e-12)
    )
    assert f.r == pytest.approx(2.0 * 2.82 * f.x_l, rel=1e-12)
    assert f.z(np.array([1.0]))[0] == pytest.approx(complex(0.0, -108.9), rel=1e-12)
    assert f.resistor_share(np.array([1.0]))[0] == 0.0
    d = hf.duty(f, {3.0: 0.01})
    assert d["r_loss_fundamental_kw"] == 0.0 and d["r_loss_kw"] > 0.0
    # without R, the main capacitor and the L-C2 branch cancel at h_n
    assert -f.x_c / 2.82 + 2.82 * f.x_l - f.x_c2 / 2.82 == pytest.approx(0.0, abs=1e-9)
    assert f.v_c1_kv == pytest.approx(33.0, rel=1e-12)


def test_the_tuning_order_is_detuned_below_the_target():
    assert hf.tuning_order(5) == pytest.approx(4.7, rel=1e-12)
    assert hf.DETUNE == 0.06


@pytest.mark.parametrize(
    "args, match",
    [
        (("MV", 33.0, 0.0, 4.7, 40.0, 60.0), "Mvar"),
        (("MV", 33.0, 10.0, 1.0, 40.0, 60.0), "tuning order"),
        (("MV", 33.0, 10.0, 4.7, 0.0, 60.0), "quality"),
        (("MV", 0.0, 10.0, 4.7, 40.0, 60.0), "kV"),
        (("MV", 33.0, 10.0, 4.7, 40.0, 0.0), "f0"),
    ],
)
def test_a_bad_design_input_is_refused(args, match):
    with pytest.raises(ContractError, match=match):
        hf.single_tuned(*args)


def test_the_corners_scale_c_and_shift_the_frequency():
    f = _hand()
    assert set(hf.CORNERS) == {
        (1.0, 1.0),
        (0.95, 0.99),
        (0.95, 1.01),
        (1.10, 0.99),
        (1.10, 1.01),
    }
    hi = f.at_corner(1.10)
    assert hi.x_c == pytest.approx(X_C / 1.10, rel=1e-12) and hi.x_l == f.x_l
    # more C tunes lower: h_n' = h_n / sqrt(1.1)
    assert math.sqrt(hi.x_c / hi.x_l) == pytest.approx(4.7 / math.sqrt(1.10), rel=1e-12)


def test_the_margin_counts_the_frequency_shift():
    # content at 4 * 1.01 = 4.04; a resonance at 4.3 is 0.26 away
    assert hf.margin(4.3, [4, 5], 1.01) == pytest.approx((0.26, 4))
    assert hf.margin(4.6, [4, 5], 0.99) == pytest.approx((0.35, 5))
    # the shift picks the nearest: 4.52 is nearer 4.04 than 5.05, though nearer 5 than 4
    assert hf.margin(4.52, [4, 5], 1.01) == pytest.approx((0.48, 4))


# --- the design step --------------------------------------------------------

import pandas as pd  # noqa: E402


def _site(source="18-pulse", spectrum=None, bank_mvar=None, i_l=20.0):
    net = pp.create_empty_network(sn_mva=100.0, f_hz=60.0)
    b = pp.create_bus(net, vn_kv=33.0, name="PoC")
    pp.create_ext_grid(
        net, b, s_sc_max_mva=800.0, s_sc_min_mva=500.0, rx_max=0.1, rx_min=0.1
    )
    if bank_mvar:
        pp.create_shunt(
            net, b, q_mvar=-bank_mvar, p_mw=0.0, step=1, max_step=1, name="C1"
        )
    units = pd.DataFrame(
        [
            {
                "unit": "drive",
                "poc": "PoC",
                "rated_mva": 20.0,
                "harmonic_source": source,
                "harmonic_spectrum": spectrum,
            }
        ]
    )
    return hf.Site(
        units=units,
        poc="PoC",
        sk_mva=500.0,
        i_l_mva=i_l,
        vn_kv=33.0,
        standard="ieee519-2014",
        net=net,
        poc_bus=b,
        cases={"max": (800.0, 0.1), "min": (500.0, 0.1)},
        buses=[("PoC", b, 33.0, None)],
        sk_max_mva=500.0,  # one level: the range has its own tests
        limits=hm.Limits(thd_pct=50.0),  # wide, as the voltage has its own tests too
    )


def test_the_smallest_passing_set_is_chosen_and_every_reject_names_its_block():
    d = hf.design(_site())  # 18-pulse demo at Isc/IL 25: the 17th fails (3 % > 2.5 %)
    rows = d.rows
    assert rows.iloc[0]["tdd_before_pct"] == pytest.approx(4.804165, rel=1e-6)
    assert rows.iloc[0]["orders"] == "17;35;37"  # each failing order
    chosen = rows[rows["verdict"] == "chosen"]
    assert len(chosen) == 1
    c = chosen.iloc[0]
    assert (c["q_mvar"], c["kind"], c["branches"]) == (5.0, "single-tuned", 1)
    assert (
        c["tdd_verdict"] == "pass"
        and c["resonance_verdict"] == "clear"
        and c["duty_verdict"] == "pass"
    )
    assert c["binding_corner"] in {hf.corner_label(*k) for k in hf.CORNERS}
    passing = rows[rows["verdict"].isin(["chosen", "pass"])]
    assert c["q_mvar"] == passing["q_mvar"].min()
    rejected = rows[rows["verdict"] == "reject"]
    assert len(rejected) and rejected["blocking"].str.len().gt(0).all()
    assert rows["note"].str.contains(hf.DEMO_SPECTRUM).all() and rows["assumed"].all()
    assert d.chosen[0].h_n == pytest.approx(17 * 0.94) and len(d.chosen) == 1
    assert (
        set(d.branches.columns) == set(hf.BRANCH_COLUMNS)
        and len(d.branches) == rows["branches"].sum()
    )
    assert not d.envelope.empty and set(d.scan["candidate"]) <= set(rows["candidate"])


def test_the_candidates_are_ordered_for_the_tie_break_and_c_type_stays_low():
    sets = hf.candidates(
        [7, 5], [("PoC", 33.0, 60.0, [2.0, 1.0]), ("MV", 11.0, 60.0, [1.0])]
    )
    keys = [(sum(b.q_mvar for b in s), len(s), s[0].bus, s[0].kind) for s in sets]
    assert keys[:4] == [
        (1.0, 1, "PoC", "single-tuned"),
        (1.0, 1, "PoC", "c-type"),
        (1.0, 1, "MV", "single-tuned"),
        (1.0, 1, "MV", "c-type"),
    ]
    assert keys == sorted(
        keys, key=lambda k: (k[0], k[1], k[2] == "MV", k[3] == "c-type")
    )
    assert [round(b.h_n, 6) for b in sets[4]] == [4.7, 6.58] and sets[4][
        0
    ].q_mvar == 0.5
    assert all(
        b.kind == "single-tuned"
        for s in hf.candidates([7, 11], [("PoC", 33.0, 60.0, [1.0])])
        for b in s
    )


def test_a_passing_screen_needs_no_filter():
    d = hf.design(_site("active-front-end"))
    assert (
        list(d.rows["verdict"]) == [hf.NO_FILTER_NEEDED]
        and d.chosen is None
        and d.branches.empty
    )


def test_without_a_spectrum_the_step_is_not_evaluated_with_its_reason():
    d = hf.design(_site(""))
    row = d.rows.iloc[0]
    assert row["verdict"] == hf.NOT_EVALUATED
    assert (
        row["note"].startswith("not evaluated: IEEE 519 is unknown")
        and "no input for drive" in row["note"]
    )


def test_a_flagged_resonance_alone_triggers_a_design():
    # h_r = sqrt(500 / 19) = 5.13 near the 5th; a declared linear unit passes IEEE 519
    d = hf.design(_site("linear", bank_mvar=19.0))
    rows = d.rows
    assert (
        rows.iloc[0]["trigger"].startswith("parallel resonance")
        and rows.iloc[0]["orders"] == "5"
    )
    assert (rows["tdd_verdict"] == "pass").all() and rows["tdd_pct"].isna().all()
    assert "demo spectrum" not in rows.iloc[0]["note"]


def test_a_resonance_on_a_non_characteristic_order_with_content_counts():
    # a bank of 52 Mvar resonates at sqrt(500 / 52) = 3.1: flagged against a 3rd the spectrum carries,
    # clear when the spectrum has no 3rd (the nearest 6k +- 1 is the 5th)
    d = hf.design(_site("", spectrum="3: 0.5", bank_mvar=52.0))
    assert (
        d.rows.iloc[0]["orders"] == "3" and "near order 3" in d.rows.iloc[0]["trigger"]
    )
    assert 3 in set(d.scan["nearest_order"])
    assert list(
        hf.design(_site("", spectrum="5: 0.5", bank_mvar=52.0)).rows["verdict"]
    ) == [hf.NO_FILTER_NEEDED]


@pytest.mark.parametrize(
    "over, why",
    [
        ({"i_l_mva": None}, "No load behind the point of connection"),
        ({"sk_mva": None}, "No short-circuit level"),
    ],
)
def test_without_load_or_fault_level_the_step_says_why(over, why):
    site = _site("6-pulse")
    for k, v in over.items():
        setattr(site, k, v)
    row = hf.design(site).rows.iloc[0]
    assert row["verdict"] == hf.NOT_EVALUATED and why in row["note"]


def test_a_resonance_trigger_without_load_cannot_be_sized():
    site = _site("linear", bank_mvar=19.0)
    site.i_l_mva = None
    row = hf.design(site).rows.iloc[0]
    assert (
        row["verdict"] == hf.NOT_EVALUATED
        and "no load behind the PoC (I_L)" in row["note"]
    )


def test_the_transfer_scales_the_grid_current_and_none_leaves_it():
    from gridspine.static import current_tdd as td

    units = _site("6-pulse").units
    kw = dict(
        sk_mva_by_poc={"PoC": 500.0},
        i_l_mva_by_poc={"PoC": 20.0},
        vn_kv_by_poc={"PoC": 33.0},
        standard="ieee519-2014",
    )
    plain = td.tdd_table(units, **kw).iloc[0]
    half = td.tdd_table(units, **kw, transfer_by_poc={"PoC": {5: 0.5}}).iloc[0]
    assert plain["i_h_pct"][5] == pytest.approx(
        30.0, rel=1e-12
    )  # 6-pulse demo: 30 % of 20 MVA
    assert half["i_h_pct"][5] == pytest.approx(15.0, rel=1e-12)
    assert half["i_h_pct"][7] == plain["i_h_pct"][7] == pytest.approx(12.0, rel=1e-12)


def test_the_filters_own_notch_is_not_a_resonance_under_a_series_capacitor():
    # a series capacitor makes the scan report |Z| minima; the 5th branch's own minimum at 4.7 sits 0.3
    # from the 5th, inside the 0.5 clearance, and must not reject the set
    site = _site("6-pulse", i_l=40.0)
    net = site.net
    far = pp.create_bus(net, vn_kv=33.0, name="far")
    net.ext_grid.at[0, "bus"] = far
    zbase = 33.0**2 / 1.0
    i = pp.create_impedance(
        net,
        far,
        site.poc_bus,
        rft_pu=0.01 / zbase,
        xft_pu=-0.2 / zbase,
        rtf_pu=0.01 / zbase,
        xtf_pu=-0.2 / zbase,
        sn_mva=1.0,
        name="SC1",
    )
    net.impedance.loc[i, "series_cap"] = True
    net.impedance.loc[i, "protection"] = "bypassed"
    d = hf.design(site)
    notch = d.scan[d.scan["verdict"] == hf.OWN_NOTCH]
    assert len(notch) and (notch["kind"] == "series").all()
    assert not d.rows["blocking"].str.contains("series resonance at h 4.7").any()
    # a series resonance away from every branch's tuning is still judged
    series = d.scan[d.scan["kind"] == "series"]
    assert "flag" in set(series["verdict"])


def test_a_nan_fault_level_or_load_is_not_evaluated_never_chosen():
    for over in ({"sk_mva": math.nan}, {"i_l_mva": math.nan}, {"i_l_mva": 0.0}):
        site = _site(
            "linear", bank_mvar=19.0
        )  # resonance-only, so IEEE 519 does not stop it
        for k, v in over.items():
            setattr(site, k, v)
        assert list(hf.design(site).rows["verdict"]) == [hf.NOT_EVALUATED]


def test_a_nan_duty_is_over_every_limit():
    d = hf.duty(_hand(), {5.0: math.nan})
    assert d["over"] == list(hf.DUTY_LIMITS) and d["verdict"] == "fail"


def test_a_c_type_branch_reports_the_nominal_fundamental_loss_zero():
    d = hf.design(_site("6-pulse", i_l=40.0))
    c = d.branches[d.branches["kind"] == "c-type"]
    assert (
        len(c)
        and (c["r_loss_fundamental_kw"] == 0.0).all()
        and (c["r_loss_kw"] > 0).all()
    )
    rows = d.rows.set_index("candidate")
    for k, grp in d.branches.groupby("candidate"):
        assert rows.at[k, "r_loss_fundamental_kw"] == pytest.approx(
            grp["r_loss_fundamental_kw"].sum()
        )
        assert rows.at[k, "r_loss_kw"] == pytest.approx(grp["r_loss_kw"].sum())


def test_the_ratio_counts_nan_and_a_zero_limit_as_over_and_a_missing_value_as_none():
    assert hf._ratio(None, 1.0) == -math.inf and hf._ratio(1.0, None) == -math.inf
    assert hf._ratio(math.nan, 1.0) == math.inf and hf._ratio(0.5, 0.0) == math.inf
    assert hf._ratio(1.0, 4.0) == 0.25


def test_the_transformer_adds_r_root_h_and_j_h_x():
    z = hf.grid_impedance([4.0], 11.0, 121.0, (0.1, 0.5))
    assert z[0] == pytest.approx(complex(0.1 * 2.0, 4.0 * 1.0 + 4.0 * 0.5), rel=1e-12)


def test_a_corner_is_judged_against_the_nameplate():
    f = _hand()
    hi = hf.duty(f.at_corner(1.10), {}, nominal=f)
    assert hi["v_rated_kv"] == hf.duty(f, {})["v_rated_kv"]
    assert hf.duty(f.at_corner(1.10), {})["v_rated_kv"] != hi["v_rated_kv"]


def test_the_notes_say_when_no_set_passes_and_when_orders_were_left_out():
    six = hf.design(_site("6-pulse"))  # fails 5, 7, 11, 13, 17, 23, 25
    assert six.chosen is None
    assert (
        six.rows["note"].str.contains("no candidate passes at every fault level").all()
    )
    assert (
        six.rows["note"]
        .str.contains(f"lowest {hf.MAX_BRANCHES} triggered orders only")
        .all()
    )
    eighteen = hf.design(_site())  # fails 17, 35, 37: a set passes
    assert (
        not eighteen.rows["note"]
        .str.contains("no candidate passes|triggered orders only")
        .any()
    )


# --- branch sets (GK A B1-B4) and the unknown-TDD ruling ---------------------


def test_one_branchs_share_in_a_two_branch_set_by_hand():
    # 33 kV, 5 Mvar each at h_n 4.7 and 6.58, q 40, grid 500 MVA, at the 5th:
    # Z_b = R + j (5 X_L - X_C / 5); Z_set = Z_b1 || Z_b2; Z_s = j 5 * 33^2 / 500
    # |I_b / I_5| = |Z_s / (Z_set + Z_s)| * |Z_set / Z_b|
    b1 = hf.single_tuned("PoC", 33.0, 5.0, 4.7, 40.0, 60.0)
    b2 = hf.single_tuned("PoC", 33.0, 5.0, 6.58, 40.0, 60.0)
    zs = hf.grid_impedance([5.0], 33.0, 500.0)
    s1, s2 = hf.branch_shares((b1, b2), zs, np.array([5.0]))
    assert s1[0] == pytest.approx(0.8084624402015765, rel=1e-9)
    assert s2[0] == pytest.approx(0.2628154181941937, rel=1e-9)
    assert hf._divide_set((b1, b2), zs, np.array([5.0]))[0][0] == pytest.approx(
        0.45520964835454925, rel=1e-9
    )


def test_an_anti_resonance_between_two_branches_on_an_order_with_content_rejects_the_set():
    # branches on the 5th and 7th; their anti-resonance near 6.1-6.4 sits on the spectrum's 6th
    d = hf.design(_site("", spectrum="5: 20, 6: 0.5, 7: 14", i_l=40.0))
    pairs = d.rows[d.rows["branches"] == 2]
    assert len(pairs) and (pairs["verdict"] == "reject").all()
    tuned = pairs[pairs["kind"] == "single-tuned + single-tuned"]
    assert len(tuned) == 6
    assert (
        tuned["blocking"]
        .str.contains(r"parallel resonance at h 6\.\d+ within 0\.5 of order 6")
        .all()
    )
    c = d.rows[d.rows["verdict"] == "chosen"].iloc[0]
    assert (c["q_mvar"], c["kind"]) == (12.0, "single-tuned")


def test_each_branch_drifts_alone_at_its_corners_and_is_named():
    corners = hf.branch_corners(2)
    labels = [lb for _, _, lb in corners]
    assert len(corners) == 5 + 2 * 4
    assert labels[0] == "nominal" and labels[1] == "all branches C -5%, f0 -1%"
    assert ((1.1, 1.0), 1.01, "branch 1 C +10%, f0 +1%") in corners
    assert ((1.0, 0.95), 0.99, "branch 2 C -5%, f0 -1%") in corners
    assert hf.branch_corners(1) == [
        ((c,), f, hf.corner_label(c, f)) for c, f in hf.CORNERS
    ]
    d = hf.design(_site("", spectrum="5: 20, 6: 0.5, 7: 14", i_l=40.0))
    assert set(d.scan.loc[d.scan["candidate"] == 2, "corner"]) == set(labels)


def test_a_resonance_only_set_with_tdd_unknown_is_unknown_and_never_chosen():
    # no unit input: IEEE 519 unknown; a 21 Mvar bank resonates at sqrt(500 / 21) = 4.88, near the 5th
    # no maximum stated, so only the 500 MVA level is judged
    import dataclasses

    site = dataclasses.replace(_site("", bank_mvar=21.0, i_l=60.0), sk_max_mva=None)
    d = hf.design(site)
    rows = d.rows
    assert d.chosen is None and "chosen" not in set(rows["verdict"])
    unknown = rows[rows["verdict"] == "unknown"]
    assert len(unknown) == 4
    u = unknown.iloc[0]
    assert (u["q_mvar"], u["kind"]) == (3.0, "c-type")
    # clear at the known level; no pass, since nobody stated the highest one
    assert u["resonance_verdict"] == u["tdd_verdict"] == "unknown"
    assert u["duty_verdict"] == hf.FUNDAMENTAL_ONLY == "fundamental only"
    assert hf.INDICATIVE in u["note"] and hf.SMALLEST_CLEARING in u["note"]
    assert unknown["note"].str.contains(hf.SMALLEST_CLEARING).sum() == 1
    assert (rows.loc[rows["verdict"] == "reject", "duty_verdict"] != "pass").all()


def test_each_branchs_current_in_a_two_branch_set_by_hand():
    # 33 kV, 5 Mvar each at h_n 4.7 and 6.58, q 40, grid 500 MVA, at the 5th, 2 MVA of plant
    # current and 1 % of U background: I_set = 2 |Z_s / (Z_set + Z_s)| / (sqrt(3) 33)
    # + 0.01 * 33 / (sqrt(3) |Z_set + Z_s|); I_b = I_set |Z_set / Z_b|
    b1 = hf.single_tuned("PoC", 33.0, 5.0, 4.7, 40.0, 60.0)
    b2 = hf.single_tuned("PoC", 33.0, 5.0, 6.58, 40.0, 60.0)

    def currents(*branches):
        z = hf.set_z(branches, [5.0])
        terms = rg.fr.Terms(z, 0.0, [5.0], 33.0)
        for b in branches:
            factor = np.abs(z / b.z([5.0]))
            parts = rg.branch_current_parts(
                terms, factor, [5], {5: 2.0}, {5: 1.0}, 33.0
            )
            yield rg.largest_currents(parts, 500.0, 500.0)[0]

    i1, i2 = currents(b1, b2)
    assert i1 == pytest.approx(0.04243327340728018, rel=1e-9)
    assert i2 == pytest.approx(0.013794232040145621, rel=1e-9)
    # alone, the 4.7 branch takes less of the 5th than beside the 6.58 branch (their anti-resonance)
    (alone,) = currents(b1)
    assert alone == pytest.approx(0.03373344571863083, rel=1e-9)


def test_without_a_spectrum_the_set_reads_unknown_and_the_spectrum_none():
    # no unit spectrum, a 19 Mvar bank flags a resonance: never "chosen", never "vendor"
    d = hf.design(_site("", bank_mvar=19.0, i_l=80.0))
    rows = d.rows
    assert d.chosen is None and "chosen" not in set(rows["verdict"])
    assert (rows["spectrum"] == "none").all()
    assert "vendor" not in set(rows["spectrum"])
    assert (
        rows.loc[rows["verdict"] == "unknown", "duty_verdict"] == "fundamental only"
    ).all()
    d = hf.design(_site("", spectrum="5: 20, 6: 0.5, 7: 14", i_l=40.0))
    assert (d.rows["spectrum"] == "vendor").all()
    # a unit declared linear has a known, empty spectrum: IEEE 519 passes and the label is not "none"
    d = hf.design(_site("linear", bank_mvar=19.0))
    assert (d.rows["tdd_verdict"] != "unknown").all() and (
        d.rows["spectrum"] == "vendor"
    ).all()


def test_the_c_types_tuned_capacitor_c2_duty_by_hand():
    # 33 kV, 10 Mvar, h_n 2.82, q_c 2, 50 Hz: X_C1 108.9, X_L = X_C2 = 108.9 / (2.82^2 - 1), R = 2 h_n X_L
    # I_1 = 1.05 U / (sqrt(3) X_C1) all through L-C2; at the 3rd C2 takes |R / (j (3 X_L - X_C2 / 3) + R)|
    # of 0.01 kA; V_C2,h = sqrt(3) I_C2,h X_C2 / h; nameplate V_R2 = its own RMS voltage here
    f = hf.c_type("MV", 33.0, 10.0, 2.82, 2.0, 50.0)
    x2 = 108.9 / (2.82**2 - 1)
    r = 2.0 * 2.82 * x2
    i1 = 1.05 * 33.0 / (math.sqrt(3) * 108.9)
    i3 = 0.01 * abs(r / (1j * (3 * x2 - x2 / 3) + r))
    v1, v3 = math.sqrt(3) * i1 * x2, math.sqrt(3) * i3 * x2 / 3
    v_r2 = math.hypot(v1, v3)
    d = hf.duty(f, {3.0: 0.01})
    assert d["c2_v_rated_kv"] == pytest.approx(v_r2, rel=1e-12)
    assert d["c2_v_rated_kv"] == pytest.approx(4.98456097974295, rel=1e-9)
    assert d["c2_q_rated_mvar"] == pytest.approx(v_r2**2 / x2, rel=1e-12)
    assert d["c2_v_rms_ratio"] == pytest.approx(1.0, rel=1e-12)
    assert d["c2_v_peak_ratio"] == pytest.approx((v1 + v3) / v_r2, rel=1e-12)
    assert d["c2_v_peak_ratio"] == pytest.approx(1.016267385327466, rel=1e-9)
    assert d["c2_i_rms_ratio"] == pytest.approx(
        math.hypot(i1, i3) * math.sqrt(3) * x2 / v_r2, rel=1e-12
    )
    assert d["c2_kvar_ratio"] == pytest.approx(
        math.sqrt(3) * (v1 * i1 + v3 * i3) * x2 / v_r2**2, rel=1e-12
    )
    # a single-tuned bank has no C2
    assert not any(k.startswith("c2_") for k in hf.duty(_hand(), {5.0: 0.01}))


def test_a_corner_judges_c2_against_the_nominal_nameplate_and_names_an_overload():
    f = hf.c_type("MV", 33.0, 10.0, 2.82, 2.0, 50.0)
    plate = hf.duty(f, {3.0: 0.01})
    rating = (plate["c2_v_rated_kv"], plate["c2_q_rated_mvar"])
    d = hf.duty(f.at_corner(0.95), {3.03: 0.01}, 1.01, nominal=f, c2_rating=rating)
    assert (d["c2_v_rated_kv"], d["c2_q_rated_mvar"]) == rating
    assert d["c2_v_rms_ratio"] == pytest.approx(0.9955708773479378, rel=1e-9)
    # a C2 nameplate 20 % under its duty overloads C2 alone; C1 still passes
    d = hf.duty(f, {3.0: 0.01}, c2_rating=(0.8 * rating[0], 0.64 * rating[1]))
    assert d["verdict"] == "fail"
    assert d["over"] == [
        "c2_v_rms_ratio",
        "c2_v_peak_ratio",
        "c2_kvar_ratio",
    ]  # 1.25, 1.27, 1.56; its current, 1.25, is under 1.35


def test_a_c_type_set_reports_c2_and_drifts_it_against_its_nominal_nameplate():
    d = hf.design(_site("", spectrum="5: 20, 6: 0.5, 7: 14", i_l=40.0))
    b, rows = d.branches, d.rows
    ct = b[b["kind"] == "c-type"]
    assert len(ct) and ct[["c2_v_rated_kv", *hf.C2_KEYS]].notna().all().all()
    # the nominal RMS voltage is 1 by construction; a corner drifts above it
    assert (ct["c2_v_rms_ratio"] > 1.0).all()
    assert b.loc[b["kind"] == "single-tuned", list(hf.C2_KEYS)].isna().all().all()
    assert rows.loc[rows["kind"] == "c-type", "c2_v_rms_ratio"].notna().all()
    assert rows.loc[rows["kind"] == "single-tuned", "c2_v_rms_ratio"].isna().all()


# --- mutant kills (H4) ---------------------------------------------------------


def test_the_c_type_is_tuned_at_h_n_with_c2_counted():
    assert hf.c_type("MV", 33.0, 10.0, 2.82, 2.0, 50.0).tuned_order == pytest.approx(
        2.82, rel=1e-12
    )


def test_an_infinite_or_nan_input_is_not_positive():
    assert hf._positive(5.0) and not hf._positive(math.inf)
    assert not hf._positive(math.nan) and not hf._positive(None)
    assert not hf._positive(0.0) and not hf._positive("x")


def test_a_tdd_only_fail_triggers_on_its_worst_order():
    tdd = {"verdict": "fail", "failing_orders": [], "worst_order": 5}
    none = pd.DataFrame(columns=["verdict", "nearest_order", "kind", "h_r"])
    assert hf._triggers(tdd, none) == [(5, "IEEE 519 fails at order 5")]
    # the 2nd triggers, the fundamental never does
    tdd = {"verdict": "fail", "failing_orders": [1, 2], "worst_order": 2}
    assert hf._triggers(tdd, none) == [(2, "IEEE 519 fails at order 2")]


def test_all_branches_drift_together_at_the_shared_corners():
    corners = hf.branch_corners(3)
    assert ((0.95, 0.95, 0.95), 0.99, "all branches C -5%, f0 -1%") in corners
    assert all(len(scales) == 3 for scales, _, _ in corners)


def test_h_p_is_the_highest_parallel_resonance_below_the_lowest_branch():
    import dataclasses

    site = _site("", spectrum="5: 20, 6: 0.5, 7: 14", i_l=40.0)
    # the min case first, so the highest resonance (the max case's 4.0) is not the first row
    site = dataclasses.replace(site, cases={"min": (500.0, 0.1), "max": (800.0, 0.1)})
    d = hf.design(site)
    c = d.rows[d.rows["verdict"] == "chosen"].iloc[0]
    nominal = d.scan[
        (d.scan["candidate"] == c["candidate"]) & (d.scan["corner"] == "nominal")
    ]
    assert list(nominal["h_r"]) == [3.8, 4.0]
    assert c["h_p"] == 4.0


def test_the_grid_share_at_a_frequency_corner_is_taken_at_h_f_by_hand():
    # 33 kV, 10 Mvar at h_n 4.7, f0 +1 %: the 5th sits at 5.05;
    # |Z_f(5.05) / (Z_f(5.05) + j 5.05 * 33^2 / 500)|
    b = hf.single_tuned("PoC", 33.0, 10.0, 4.7, 40.0, 60.0)
    hs = np.array([5.05])
    t = fr.Terms(hf.set_z((b,), hs), 0.0, hs, 33.0).share(1.0 / 500.0)
    assert t[0, 0] == pytest.approx(0.24423463480782368, rel=1e-9)


def test_a_bad_tuning_order_infinity_is_refused():
    with pytest.raises(hf.ContractError, match="tuning order"):
        hf.single_tuned("PoC", 33.0, 10.0, math.inf, 40.0, 60.0)


def test_the_chosen_set_and_its_duty_are_pinned_and_background_adds_to_it():
    # regression literals of the two-branch demo site (see the hand tests for the formulas)
    import dataclasses

    site = _site("", spectrum="5: 20, 6: 0.5, 7: 14", i_l=40.0)
    keys = ("v_rms_ratio", "v_peak_ratio", "i_rms_ratio", "kvar_ratio", "r_loss_kw")
    c = hf.design(site).rows.query("verdict == 'chosen'").iloc[0]
    assert (c["candidate"], c["q_mvar"], c["q_pct_of_i_l"]) == (20, 12.0, 30.0)
    assert (c["bus"], c["vn_kv"], c["branches"], c["f0_hz"]) == ("PoC", 33.0, 1, 60.0)
    assert (c["connection"], c["tdd_limit_pct"], c["worst_order"]) == (
        "ungrounded wye",
        5.0,
        7,
    )
    assert (c["tdd_verdict"], c["resonance_verdict"], c["duty_verdict"]) == (
        "pass",
        "clear",
        "pass",
    )
    assert c["label"] == hf.LABEL and bool(c["assumed"])
    assert c["binding_corner"] == "C +10%, f0 +1%"
    assert c["tdd_pct"] == pytest.approx(4.113760019516569, rel=1e-9)
    plain = (1.0067092427328355, 1.0755747267424962, 1.1441383062201016)
    plain += (1.1342944266786743, 96.48608905005973)
    assert [c[k] for k in keys] == pytest.approx(plain, rel=1e-9)
    # 1 % of U background on the 5th adds to every duty ratio and the loss
    bg = hf.design(dataclasses.replace(site, background_pct={5: 1.0, 6: 0.0, 7: 0.0}))
    c = bg.rows.query("verdict == 'chosen'").iloc[0]
    more = (1.007156260004461, 1.0910478735658111, 1.1562144549191755)
    more += (1.13929521911861, 98.5336203214964)
    assert [c[k] for k in keys] == pytest.approx(more, rel=1e-9)


def test_exactly_max_branches_triggered_orders_leave_none_out():
    d = hf.design(_site("", spectrum="5: 20, 7: 14, 11: 9, 13: 7", i_l=40.0))
    assert (d.rows["orders"] == "5;7;11;13").all() and hf.MAX_BRANCHES == 4
    assert not d.rows["note"].str.contains("triggered orders only").any()


def test_the_envelope_is_the_chosen_sets_nominal_re_scan():
    from gridspine.static import harmonic_scan as hscan

    site = _site("", spectrum="5: 20, 6: 0.5, 7: 14", i_l=40.0)
    d = hf.design(site)
    again = hscan.impedance_scan(
        site.net,
        site.poc_bus,
        site.cases,
        filters=tuple((site.poc_bus, b.z) for b in d.chosen),
    ).envelope
    cols = ["h", "x_min_ohm", "x_max_ohm", "z_max_ohm"]
    pd.testing.assert_frame_equal(
        d.envelope[cols].reset_index(drop=True), again[cols].reset_index(drop=True)
    )


def test_h_p_leaves_out_the_anti_resonance_above_the_lowest_branch():
    # a 5th + 7th set at nominal: parallel rows near 4.5 (below h_n 4.7) and above 5.5 (between
    # the branches, 5.9 and up); h_p is the highest of the former
    d = hf.design(_site("", spectrum="5: 20, 6: 0.5, 7: 14", i_l=40.0))
    s = d.scan
    for k in d.rows.loc[d.rows["kind"] == "single-tuned + single-tuned", "candidate"]:
        n = s[
            (s["candidate"] == k)
            & (s["corner"] == "nominal")
            & (s["kind"] == "parallel")
        ]
        assert n["h_r"].max() > 5.5
        h_p = d.rows.loc[d.rows["candidate"] == k, "h_p"].iloc[0]
        assert h_p == n.loc[n["h_r"] < 4.7, "h_r"].max() < 4.7


@pytest.mark.parametrize("arg", [0, 1, 3, 4])
def test_an_infinite_design_input_is_refused(arg):
    args = [33.0, 10.0, 4.7, 40.0, 60.0]
    args[arg] = math.inf
    with pytest.raises(hf.ContractError, match="must be positive"):
        hf.single_tuned("PoC", *args)


def test_an_order_with_zero_content_is_not_judged():
    site = _site("", spectrum="5: 20, 6: 0.5, 7: 14", i_l=40.0)
    import dataclasses

    site = dataclasses.replace(site, background_pct={8: 0.0, 10: 0.4})
    orders = hf._orders(site, {5: 1.0, 6: 0.0, 9: 0.2})
    assert 6 not in orders and 8 not in orders
    assert {5, 7, 9, 10} <= set(orders)


def _c2_by_hand(x1, x2, xl, r, f, currents, plate=None):
    """C2's four IEEE 18 ratios from first principles (no ``duty``): ``currents`` {h: I_f kA}."""
    v, i2 = [], []
    for h, i in currents.items():
        zb = 1j * (h * xl - x2 / h)
        i2.append(i * abs(r / (zb + r)))
        v.append(math.sqrt(3) * i2[-1] * x2 / h)
    v_rms = math.sqrt(sum(x * x for x in v))
    v_r2, q_r2 = plate or (v_rms, v_rms**2 / x2)
    x2_plate = v_r2**2 / q_r2
    return {
        "c2_v_rated_kv": v_r2,
        "c2_q_rated_mvar": q_r2,
        "c2_v_rms_ratio": v_rms / v_r2,
        "c2_v_peak_ratio": sum(v) / v_r2,
        "c2_i_rms_ratio": math.sqrt(sum(x * x for x in i2))
        * math.sqrt(3)
        * x2_plate
        / v_r2,
        "c2_kvar_ratio": math.sqrt(3) * sum(a * b for a, b in zip(v, i2)) / q_r2,
    }


def test_c2s_nameplate_and_a_corners_ratios_from_first_principles():
    # GK A ruling on H3, C3: 33 kV, 10 Mvar, h_n 2.82, q_c 2, 50 Hz, 0.01 kA of the 3rd
    x1 = 108.9
    x2 = xl = x1 / (2.82**2 - 1)
    r = 2.0 * 2.82 * xl
    f = hf.c_type("MV", 33.0, 10.0, 2.82, 2.0, 50.0)
    assert (f.x_c, f.x_c2, f.x_l, f.r) == pytest.approx((x1, x2, xl, r), rel=1e-12)

    def i_fund(c, ff):  # 1.05 U over |Z_f| at f / f0 = ff, capacitances scaled by c
        zb = 1j * (ff * xl - x2 / c / ff)
        return 1.05 * 33.0 / (math.sqrt(3) * abs(-1j * x1 / c / ff + zb * r / (zb + r)))

    nominal = _c2_by_hand(x1, x2, xl, r, 1.0, {1.0: i_fund(1, 1.0), 3.0: 0.01})
    d = hf.duty(f, {3.0: 0.01})
    for key, value in nominal.items():
        assert d[key] == pytest.approx(value, rel=1e-12), key
    plate = (nominal["c2_v_rated_kv"], nominal["c2_q_rated_mvar"])
    # C -5 %, f0 +1 %: the bank's X_C1 and X_C2 / 0.95, the 3rd at 3.03, judged on the nominal plate
    corner = _c2_by_hand(
        x1 / 0.95, x2 / 0.95, xl, r, 1.01, {1.01: i_fund(0.95, 1.01), 3.03: 0.01}, plate
    )
    d = hf.duty(f.at_corner(0.95), {3.03: 0.01}, 1.01, nominal=f, c2_rating=plate)
    for key, value in corner.items():
        assert d[key] == pytest.approx(value, rel=1e-12), key


def test_c2s_peak_and_current_bite_at_nominal_without_a_corner():
    # 0.4 kA of the 3rd: C2's own nameplate holds its RMS V at 1, yet I_C2,3 = 3 V_C2,3 / X_C2 lifts
    # the RMS current over 1.35 and the arithmetic peak over 1.20
    x1 = 108.9
    x2 = xl = x1 / (2.82**2 - 1)
    r = 2.0 * 2.82 * xl
    i1 = 1.05 * 33.0 / (math.sqrt(3) * x1)
    hand = _c2_by_hand(x1, x2, xl, r, 1.0, {1.0: i1, 3.0: 0.4})
    assert hand["c2_v_rms_ratio"] == pytest.approx(1.0)
    assert hand["c2_i_rms_ratio"] > 1.35 and hand["c2_v_peak_ratio"] > 1.20
    d = hf.duty(hf.c_type("MV", 33.0, 10.0, 2.82, 2.0, 50.0), {3.0: 0.4})
    for key, value in hand.items():
        assert d[key] == pytest.approx(value, rel=1e-12), key
    assert {"c2_v_peak_ratio", "c2_i_rms_ratio"} <= set(d["over"]) and d[
        "verdict"
    ] == "fail"


def test_with_tdd_unknown_c2_is_fundamental_only_and_a_specification():
    import dataclasses

    # no unit spectrum, a 1 % 5th background: the duty still covers the fundamental only
    site = dataclasses.replace(
        _site("", bank_mvar=21.0, i_l=60.0), background_pct={5: 1.0}, sk_max_mva=None
    )
    d = hf.design(site)
    u = d.rows[d.rows["verdict"] == "unknown"].iloc[0]
    assert u["kind"] == "c-type" and u["duty_verdict"] == hf.FUNDAMENTAL_ONLY
    assert hf.C2_SPEC in u["note"]
    assert hf.C2_SPEC == (
        "C2 rating (c2_v_rated_kv, c2_q_rated_mvar) sized by the screen (assumed): "
        "the C2 the vendor must meet, not a verified C2"
    )
    b = d.branches[d.branches["candidate"] == u["candidate"]].iloc[0]
    # one order only: the peak equals the RMS, and C2's RMS current ratio is the voltage's
    assert b["v_peak_ratio"] == pytest.approx(b["v_rms_ratio"], rel=1e-12)
    assert b["c2_v_peak_ratio"] == pytest.approx(b["c2_v_rms_ratio"], rel=1e-12)
    assert (
        d.rows.loc[d.rows["kind"] == "single-tuned", "note"]
        .str.contains("C2 rating")
        .sum()
        == 0
    )


# --- series-capacitor fixtures (GK A N3) ---------------------------------------


def _series_cap_site(x_ohm, **kw):
    """``_site`` with the grid behind a bypass-protected series capacitor of ``x_ohm``."""
    site = _site(**kw)
    net = site.net
    far = pp.create_bus(net, vn_kv=33.0, name="far")
    net.ext_grid.at[0, "bus"] = far
    zbase = 33.0**2 / 1.0
    i = pp.create_impedance(
        net,
        far,
        site.poc_bus,
        rft_pu=0.01 / zbase,
        xft_pu=-x_ohm / zbase,
        rtf_pu=0.01 / zbase,
        xtf_pu=-x_ohm / zbase,
        sn_mva=1.0,
        name="SC1",
    )
    net.impedance.loc[i, "series_cap"] = True
    net.impedance.loc[i, "protection"] = "bypassed"
    return site


def test_a_passing_set_under_a_series_capacitor_names_its_corner_without_its_own_notch():
    # the branches' own notches sit 0.3 from their orders; counting them would name the corner
    # where a notch is nearest an order (C -5 %, f0 -1 %) instead of the duty's
    d = hf.design(_series_cap_site(0.2, source="", spectrum="5: 20, 7: 14", i_l=40.0))
    assert (d.scan["verdict"] == hf.OWN_NOTCH).any()
    c = d.rows[d.rows["verdict"] == "chosen"].iloc[0]
    assert (c["candidate"], c["binding_corner"]) == (20, "C +10%, f0 +1%")


def test_h_p_leaves_out_a_series_resonance_below_the_lowest_branch():
    # a 12 ohm series capacitor puts series resonances near h 2.4-2.8, below every 5th branch
    d = hf.design(_series_cap_site(12.0, source="", spectrum="5: 20, 7: 14", i_l=40.0))
    s, b = d.scan, d.branches
    below = 0
    for k, h_p in d.rows[["candidate", "h_p"]].itertuples(index=False):
        h_n = b.loc[(b["candidate"] == k) & (b["branch"] == 1), "h_n"].iloc[0]
        nom = s[(s["candidate"] == k) & (s["corner"] == "nominal") & (s["h_r"] < h_n)]
        par = nom.loc[nom["kind"] == "parallel", "h_r"]
        ser = nom.loc[
            (nom["kind"] == "series") & (nom["verdict"] != hf.OWN_NOTCH), "h_r"
        ]
        assert (h_p == par.max()) if len(par) else pd.isna(h_p)
        below += bool(len(ser)) and (not len(par) or ser.max() > par.max())
    assert below  # a series row would have changed h_p


def test_c2s_peak_fails_at_nominal_when_v3_equals_v1():
    # GK A N2: V_C2,3 = V_C2,1 against C2's own nameplate, no corner: the RMS is sqrt(2) V_1, the
    # arithmetic peak 2 V_1, so the peak ratio is sqrt(2) > 1.20. V_C2,h = sqrt(3) I_C2,h X_C2 / h,
    # so I_C2,3 = 3 I_1, i.e. I_f,3 = 3 I_1 / |R / (j (3 X_L - X_C2 / 3) + R)|
    x1 = 108.9
    x2 = xl = x1 / (2.82**2 - 1)
    r = 2.0 * 2.82 * xl
    i1 = 1.05 * 33.0 / (math.sqrt(3) * x1)
    i3 = 3 * i1 / abs(r / (1j * (3 * xl - x2 / 3) + r))
    d = hf.duty(hf.c_type("MV", 33.0, 10.0, 2.82, 2.0, 50.0), {3.0: i3})
    assert d["c2_v_rms_ratio"] == pytest.approx(1.0, rel=1e-12)
    assert d["c2_v_peak_ratio"] == pytest.approx(math.sqrt(2), rel=1e-12)
    assert "c2_v_peak_ratio" in d["over"] and d["verdict"] == "fail"


def test_a_campus_with_no_harmonic_source_is_not_evaluated_never_a_pass():
    """
    No unit at all: IEEE 519 is unknown (``NO_SOURCE``), so without a flagged resonance the step is not
    evaluated, never "no filter needed" (DC review 08 PR2: the hub campus has no harmonic source).
    """
    site = _site()
    site.units = site.units.iloc[0:0]
    d = hf.design(site)
    (row,) = d.rows.to_dict("records")
    assert row["verdict"] == hf.NOT_EVALUATED
    assert (
        row["note"]
        == f"not evaluated: IEEE 519 is unknown ({hf.NO_SOURCE}) and no resonance flags"
    )
    assert d.chosen is None
