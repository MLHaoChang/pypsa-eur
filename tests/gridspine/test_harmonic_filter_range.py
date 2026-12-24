"""
Engine checks E6-02 and E6-06: a harmonic filter set is held to its limits at every fault level,
harmonic voltage included, and what cannot be judged never passes.
"""

import math

import numpy as np
import pandapower as pp
import pandas as pd
import pytest

from gridspine.schema.contracts import ContractError
from gridspine.static import filter_range as rg
from gridspine.static import harmonic_filter as hf
from gridspine.static import harmonic_scan as hs
from gridspine.static import harmonics as hm
from gridspine.templates.grid_codes import load_grid_code

SPEC = {5: 20.0, 7: 9.0, 11: 4.5, 13: 3.0}
EU, _ = hm.limits_from_profile(load_grid_code("eu_rfg_dcc_ce"))
WIDE = hm.Limits(thd_pct=90.0)
VN = 20.0


LOOSE_7 = {5: 2.0, 7: 9.0}


def _site(smin, smax, i_l, mva, spec=None, limits=WIDE, stated=True, **over):
    net = pp.create_empty_network(f_hz=50, sn_mva=100)
    b = pp.create_bus(net, VN, name="PoC")
    pp.create_ext_grid(
        net, b, s_sc_max_mva=smax, s_sc_min_mva=smin, rx_max=0.1, rx_min=0.1
    )
    bank = over.pop("bank", None)
    if bank:
        pp.create_shunt(net, b, q_mvar=-bank, p_mw=0.0, max_step=1, name="C1")
    units = pd.DataFrame(
        [
            {
                "unit": "drive",
                "poc": "PoC",
                "rated_mva": mva,
                "harmonic_source": "",
                "harmonic_spectrum": SPEC if spec is None else spec,
                "post_filter": False,
            }
        ]
    )
    return hf.Site(
        units=units,
        poc="PoC",
        sk_mva=smin,
        i_l_mva=i_l,
        vn_kv=VN,
        standard="ieee519-2014",
        net=net,
        poc_bus=b,
        cases={"max": (smax, 0.1), "min": (smin, 0.1)},
        buses=[("PoC", b, VN, None)],
        sk_max_mva=smax if stated else None,
        limits=limits,
        **over,
    )


def _branch_z(b, h):
    z_l = 1j * (h * b.x_l - (b.x_c2 or 0.0) / h)
    if b.x_c2 is None:
        return b.r + z_l - 1j * b.x_c / h
    return -1j * b.x_c / h + 1.0 / (1.0 / b.r + 1.0 / z_l)


def _by_hand(branches, scales, f, spec, mva, i_l, s, bank=0.0):
    """Each order's grid current in % of I_L and voltage in %: a nodal solve of source, set, bank and grid."""
    i, u = {}, {}
    for h, pct in spec.items():
        y = 1.0 / (1j * h * f * VN**2 / s)
        y_f = sum(
            1.0 / _branch_z(b.at_corner(c), h * f) for b, c in zip(branches, scales)
        )
        y_c = 1j * h * f * bank / VN**2
        i[h] = pct * mva / i_l * abs(y / (y + y_f))
        u[h] = pct * mva * abs(1.0 / (y + y_f + y_c)) / VN**2
    return i, u


def _rss(d):
    return math.sqrt(sum(v * v for v in d.values()))


def _limits(ratio):
    """IEEE 519-2014 Table 2 by hand: (h < 11, h < 17, TDD) of the Isc/IL row, both rows at an edge."""
    rows = ((20, 4.0, 2.0, 5.0), (50, 7.0, 3.5, 8.0), (100, 10.0, 4.5, 12.0))
    at = next(i for i, r in enumerate(rows) if ratio < r[0])
    return rows[at][1:]


@pytest.mark.parametrize(
    "smin, smax, i_l, mva",
    [(500, 900, 47, 20), (400, 700, 38, 15), (400, 600, 32, 14), (600, 1500, 50, 25)],
)
def test_the_chosen_set_passes_by_hand_at_2000_levels_and_every_corner(
    smin, smax, i_l, mva
):
    d = hf.design(_site(smin, smax, i_l, mva))
    rows = d.rows
    if (smin, smax) == (500, 900):  # the finding: 5.015 % of 5 % at 900 MVA
        small = rows[(rows["q_mvar"].round(2) == 7.05) & (rows["branches"] == 1)]
        assert len(small) and (small["verdict"] == "reject").all()
    if smax == 1500:
        assert d.chosen is None and (rows["verdict"] == "reject").all()
        return  # test_a_set_rejected_for_its_current_alone_fails_by_hand
    assert d.chosen is not None
    levels = [smin, smax, *np.random.default_rng(602).uniform(smin, smax, 1998)]
    for scales, f, label in hf.branch_corners(len(d.chosen)):
        for s in levels:
            i, _ = _by_hand(d.chosen, scales, f, SPEC, mva, i_l, s)
            low, high, total = _limits(s / i_l)
            assert _rss(i) <= total * (1 + 1e-6), (label, s)
            assert all(
                v <= (low if h < 11 else high) * (1 + 1e-6) for h, v in i.items()
            )


def test_a_set_rejected_for_its_current_alone_fails_by_hand():
    smin, smax, i_l, mva = 600, 1500, 50, 25
    d = hf.design(_site(smin, smax, i_l, mva))
    checked = 0
    for r in d.rows[d.rows["kind"] == "single-tuned"].itertuples():
        if "duty" in r.blocking or "resonance" in r.blocking:
            continue
        b = d.branches[d.branches["candidate"] == r.candidate].iloc[0]
        filt = hf.single_tuned("PoC", VN, r.q_mvar, b["h_n"], b["quality"], 50.0)
        fails = False
        for c, f in hf.CORNERS:
            for s in np.linspace(smin, smax, 400):
                i, _ = _by_hand([filt], [c], f, SPEC, mva, i_l, s)
                low, high, total = _limits(s / i_l)
                fails |= _rss(i) > total or any(
                    v > (low if h < 11 else high) for h, v in i.items()
                )
        assert fails, r.blocking
        checked += 1
    assert checked


def test_a_wider_range_never_chooses_a_smaller_set():
    q = []
    for smax in (500, 700, 900):
        r = hf.design(_site(500, smax, 47, 20)).rows
        c = r[r["verdict"] == "chosen"]
        q.append(c["q_mvar"].iloc[0] if len(c) else math.inf)
    assert q[0] == pytest.approx(7.05) and q == sorted(q) and q[2] > q[0]


@pytest.mark.parametrize(
    "spec", [{5: 3.9, 7: 2.0}, {5: 14.0, 7: 7.0, 11: 4.0, 13: 3.0}]
)
def test_a_failing_voltage_limit_is_never_no_filter_needed_nor_chosen(spec):
    d = hf.design(_site(250, 300, 40, 40, spec, limits=EU))
    assert hf.NO_FILTER_NEEDED not in set(d.rows["verdict"])
    assert "harmonic voltage" in d.rows.iloc[0]["trigger"]
    for r in d.rows.itertuples():
        if r.verdict != "chosen":
            assert r.verdict in ("reject", "pass")  # a larger set that passes too
            continue
        for scales, f, _ in hf.branch_corners(len(d.chosen)):
            for s in np.linspace(250, 300, 200):
                _, u = _by_hand(d.chosen, scales, f, spec, 40, 40, s)
                assert _rss(u) <= EU.thd_pct * (1 + 1e-6)
                assert all(v <= EU.orders_pct[h] * (1 + 1e-6) for h, v in u.items())


@pytest.mark.parametrize(
    "over, why",
    [
        ({"stated": False}, hf.NO_SK_MAX),
        ({"sk_min_stated": False}, hf.NO_SK_MIN),
        ({"limits": None}, hf.NO_U_LIMITS),
        ({"limits": hm.Limits()}, hf.NO_U_LIMITS),
        ({"background_pct": {5: 0.1}}, hf.NOT_MEASURED.format(orders="7")),
    ],
)
def test_what_is_missing_is_named_and_never_passes(over, why):
    clean = {5: 0.5, 7: 0.3}
    row = hf.design(_site(500, 900, 47, 20, clean, **over)).rows.iloc[0]
    assert row["verdict"] == hf.NOT_EVALUATED and why in row["note"]
    # with a filter to design: a fail stays a fail, only a pass turns unknown
    spec = {5: 20.0, 7: 0.3}
    known = hf.design(_site(500, 900, 47, 20, spec)).rows
    rows = hf.design(_site(500, 900, 47, 20, spec, **over)).rows
    assert not {"chosen", "pass"} & set(rows["verdict"])
    assert "unknown" in set(rows["verdict"])
    assert (
        rows.loc[rows["verdict"] == "unknown", "not_judged"]
        .str.contains(why, regex=False)
        .all()
    )
    assert set(known.loc[known["verdict"] != "reject", "candidate"]) <= set(
        rows.loc[rows["verdict"] == "unknown", "candidate"]
    )


def test_a_clean_site_with_everything_stated_needs_no_filter():
    row = hf.design(_site(500, 900, 47, 20, {5: 0.5, 7: 0.3})).rows.iloc[0]
    assert row["verdict"] == hf.NO_FILTER_NEEDED


def test_a_background_over_its_limit_alone_buys_no_filter_and_is_named():
    over = {"limits": EU, "background_pct": {5: 9.0, 7: 0.1}}
    row = hf.design(_site(5000, 9000, 40, 40, {5: 0.5, 7: 0.3}, **over)).rows.iloc[0]
    assert row["verdict"] == hf.NOT_EVALUATED
    assert "the background alone is over" in row["note"] and "order 5" in row["note"]


def test_a_maximum_below_the_minimum_is_refused():
    with pytest.raises(ContractError, match="is below the lowest"):
        hf.design(_site(900, 500, 47, 20))


def test_the_worst_level_can_lie_strictly_inside_the_range():
    # a set below its tuning is capacitive: with the grid it resonates at one level in between
    z_f = np.array([0.02 - 2.0j])
    terms = rg.fr.Terms(z_f, 0.0, [5.0], VN)
    s = 5 * VN**2 / 2.0
    f = rg.current(terms, [5], {5: 1.0}, 40.0, VN, 0.5 * s, 2 * s, strictest=False)
    assert f.verdict == "fail" and f.sk_mva == pytest.approx(s, rel=1e-3)
    # 1 MVA of 40 is 2.5 %, times |Z_f| / R where the reactances cancel
    assert f.value == pytest.approx(2.5 * abs(z_f[0]) / 0.02, rel=1e-3)
    u, over = rg.voltage(
        [("none", terms, [np.ones(1)])],
        [5],
        {5: 1.0},
        {},
        hm.Limits(orders_pct={5: 2.0}),
        "iec",
        0.5 * s,
        2 * s,
    )
    assert u.verdict == "fail" and over == [5]
    assert u.sk_mva == pytest.approx(s, rel=1e-2)


def test_each_level_takes_its_own_row_and_an_edge_takes_both():
    flat = rg.fr.Terms(
        np.array([1e9 + 0j]), 0.0, [5.0], VN
    )  # no filter: all of it to the grid
    # 6 % of the 5th: over 4 % (Isc/IL < 20), under 7 % (20 to 50)

    def at(lo, hi, gen=False):
        return rg.current(flat, [5], {5: 6.0}, 100.0, VN, lo, hi, gen)

    assert at(2100, 4000).verdict == "pass"
    assert at(1500, 1900).verdict == "fail" and not at(1500, 1900).reading
    crossing = at(1500, 4000)
    assert (
        crossing.verdict == "fail" and crossing.reading
    )  # the maximum's row passes it
    assert crossing.sk_mva <= 2000.0
    assert at(1500, 2000).verdict == "fail" and at(2001, 4000).verdict == "pass"
    assert (
        at(2000, 4000).verdict == "fail"
    )  # the edge itself belongs to the row below too
    generation = at(2100, 4000, True)
    assert generation.verdict == "fail" and generation.reading
    assert at(3000, 3000, True).reading  # also at a single level
    assert not at(2100, 4000).reading  # nothing to say on a pass


def test_the_sites_own_capacitor_bank_is_in_the_voltage():
    # 500 MVA and 20 Mvar resonate at the 5th: the bank multiplies the voltage, the screen alone does not see it
    site = _site(450, 550, 47, 20, {5: 0.5}, limits=EU, bank=20.0)
    z = rg.SiteImpedance(site.net, site.poc_bus)
    states = z.terms([5.0])
    assert [s for s, *_ in states] == ["C1=0/1", "C1=1/1"]
    f, over = rg.voltage(states, [5], {5: 0.1}, {}, EU, "iec", 450, 550)
    assert f.verdict == "fail" and over == [5] and "C1=1/1" in f.text
    plain, _ = rg.voltage(states[:1], [5], {5: 0.1}, {}, EU, "iec", 450, 550)
    assert plain.verdict == "pass"
    assert plain.value == pytest.approx(100 * 5 * 0.1 / 450, rel=1e-3)
    b = hf.single_tuned("PoC", VN, 5.0, 4.7, 40.0, 50.0)
    with_set = z.terms([5.0], [(site.poc_bus, b.z)])[1][1].voltage(1 / 500.0)[0, 0]
    _, u = _by_hand((b,), (1.0,), 1.0, {5: 1.0}, 1.0, 1.0, 500.0, bank=20.0)
    assert with_set == pytest.approx(100 * u[5] / 1.0, rel=1e-6)


def test_the_background_a_set_amplifies_is_counted():
    # below its tuning a set resonates with the grid: 0.5 % measured becomes more than the 2 % limit
    b = hf.single_tuned("PoC", VN, 20.0, 10.0, 40.0, 50.0)
    site = _site(450, 550, 47, 20, bank=None)
    states = rg.SiteImpedance(site.net, site.poc_bus).terms(
        [5.0], [(site.poc_bus, b.z)]
    )
    f, _ = rg.voltage(states, [5], {}, {5: 0.5}, EU, "iec", 450, 550)
    h = 5.0
    left = [
        0.5 * abs(_branch_z(b, h) / (_branch_z(b, h) + 1j * h * VN**2 / s))
        for s in np.linspace(450, 550, 2000)
    ]
    assert f.value == pytest.approx(max(left), rel=2e-3) and f.value > 0.5


def test_a_resonance_that_crosses_an_order_only_inside_the_range_is_flagged():
    site = _site(400, 720, 47, 20, {5: 0.1}, bank=20.0)
    # sqrt(400/20) = 4.47 and sqrt(720/1.1/20) = 5.72: at both ends 0.5 or more from the 5th
    ends = hs.impedance_scan(site.net, site.poc_bus, site.cases, spectrum_orders=[5])
    assert len(ends.resonance) and (abs(ends.resonance["h_r"] - 5) >= 0.5).all()
    verdict, text, order = rg.swept_resonances(
        lambda z: {"C1=1/1": [4.4 + 1.3 * z]}, [5], 1.0, 0.5, 0.1, 50.0
    )
    assert (verdict, order) == ("flag", 5) and "h 4.40 and h 5.70" in text
    rows = hf.design(site).rows
    assert "parallel resonance" in rows.iloc[0]["trigger"]


@pytest.mark.parametrize(
    "scan, verdict",
    [
        (lambda z: {"a": [3.0 + z, 8.0 + z]}, "clear"),
        (lambda z: {"a": [3.0 + z, 8.0 + 3 * z]}, "flag"),
        (
            lambda z: {"a": [3.0 + z, 40.0]} if z < 0.5 else {"a": [3.0 + z]},
            "clear",
        ),  # damped out at 40, no order near
        (
            lambda z: {"a": [3.0]} if z < 0.3 else {"a": [3.0, 9.0]},
            "clear",
        ),  # rises out of the damping at 9, no order near
        (
            lambda z: {"a": [44.0 + 8 * z] if 44.0 + 8 * z <= 50 else []},
            "flag",
        ),  # leaves at the top, over the 49th
        (lambda z: {"a": [10.0] if z > 0.4 else []}, "clear"),
        (lambda z: {"a": [10.8] if z > 0.4 else []}, "flag"),
        (
            lambda z: {"a": [3.0 + 6 * z, 7.7 + 6 * z]},
            "flag",
        ),  # passes the other's start: halved
        (lambda z: {"a": [], "b": [9.0 + 2 * z]}, "flag"),
        (lambda z: {"a": [20.0] if z == 0 else [15.0]}, "unknown"),  # falls: no path
        (
            lambda z: {"a": [9.0] if z < 0.5 else [13.0, 20.0]},
            "clear",
        ),  # one ends at 9, two others come in: too far apart to be one that passed the 11th
        (
            # the first is damped out at 9.3 and a third comes in at 16: neither passed the 11th
            lambda z: {
                "a": [8.6 + 2 * z] * (z < 0.4) + [12.0 + z] + [15.5 + z] * (z > 0.7)
            },
            "clear",
        ),
    ],
)
def test_the_paths_of_the_resonances(scan, verdict):
    assert rg.swept_resonances(scan, [11, 49], 1.0, 0.5, 0.1, 50.0)[0] == verdict


def test_an_exact_clearance_is_clear_as_the_scan_judges_it():
    assert (
        rg.swept_resonances(lambda z: {"a": [5.5]}, [5], 1.0, 0.5, 0.1, 50.0)[0]
        == "clear"
    )


def test_the_duty_is_the_worst_single_level_not_the_sum_of_worsts():
    site = _site(500, 900, 47, 20)
    d = hf.design(site)
    b = d.branches.iloc[0]
    row = d.rows.iloc[0]
    filt = hf.single_tuned("PoC", VN, row["q_mvar"], b["h_n"], b["quality"], 50.0)
    peak = 0.0
    for s in np.linspace(500, 900, 400):
        for c, f in hf.CORNERS:
            at = filt.at_corner(c)
            i = {}
            for h, pct in SPEC.items():
                z_s = 1j * h * f * VN**2 / s
                share = abs(z_s / (z_s + _branch_z(at, h * f)))
                i[h * f] = pct / 100 * 20 * share / (math.sqrt(3) * VN)
            peak = max(peak, hf.duty(at, i, f, nominal=filt)["v_peak_ratio"])
    assert row["v_peak_ratio"] >= peak * (1 - 1e-6)


def test_a_column_never_reads_pass_for_what_was_not_judged():
    spec = {5: 20.0, 7: 0.3}
    known = hf.design(_site(500, 900, 47, 20, spec)).rows
    columns = ["tdd_verdict", "voltage_verdict", "resonance_verdict", "duty_verdict"]
    assert {"pass", "clear"} <= set(known[columns].to_numpy().ravel())
    # no stated maximum: one level alone passes nothing
    rows = hf.design(_site(500, 900, 47, 20, spec, stated=False)).rows
    assert not {"pass", "clear"} & set(rows[columns].to_numpy().ravel())
    assert "fail" in set(rows["tdd_verdict"]) or "flag" in set(
        rows["resonance_verdict"]
    )
    assert (known["sk_min_mva"] == 500).all() and (known["sk_max_mva"] == 900).all()
    # everything known: the voltage can pass
    limits = hm.Limits(orders_pct=dict.fromkeys(spec, 50.0))
    for over in ({}, {"background_pct": {5: 0.1, 7: 0.1}}, {"limits": limits}):
        rows = hf.design(_site(500, 900, 47, 20, spec, **over)).rows
        assert "pass" in set(rows["voltage_verdict"]), over
    # a background measured at some of the orders only leaves the voltage open, not the rest
    rows = hf.design(_site(500, 900, 47, 20, spec, background_pct={5: 0.1})).rows
    assert "pass" not in set(rows["voltage_verdict"]) and "pass" in set(
        rows["tdd_verdict"]
    )


def test_a_background_the_sites_own_bank_lifts_over_the_limit_is_named():
    # the plant emits no 3rd; a 55 Mvar bank and 500 MVA resonate at sqrt(500/55) = 3.0
    over = {"limits": EU, "background_pct": {3: 0.5, 7: 0.0}, "bank": 55.0}
    d = hf.design(_site(490, 510, 47, 20, {7: 0.01}, **over))
    note = d.rows.iloc[0]["note"]
    assert "amplified by the site's own capacitor banks and cables, is over" in note
    assert "order 3" in note and not note.rstrip().endswith(";")


def test_what_is_too_close_without_a_filter_does_not_hold_a_set_back(monkeypatch):
    real = hf._voltage_before
    monkeypatch.setattr(
        hf,
        "_voltage_before",
        lambda *a: {**real(*a), "verdict": "unknown", "text": "x"},
    )
    assert hf.design(_site(500, 700, 47, 20)).chosen is not None


def _mv_site(**over):
    """33/11 kV, the filter at 11 kV: a set below its tuning cancels the transformer's reactance."""
    net = pp.create_empty_network(f_hz=50, sn_mva=100)
    hv, mv = pp.create_bus(net, 33.0, name="PoC"), pp.create_bus(net, 11.0, name="MV")
    pp.create_ext_grid(
        net, hv, s_sc_max_mva=255.3, s_sc_min_mva=236.7, rx_max=0.1, rx_min=0.1
    )
    pp.create_transformer_from_parameters(
        net,
        hv,
        mv,
        sn_mva=57.7,
        vn_hv_kv=33.0,
        vn_lv_kv=11.0,
        vk_percent=12.94,
        vkr_percent=0.4,
        pfe_kw=0,
        i0_percent=0,
    )
    z = 0.1294 * 11.0**2 / 57.7
    r = 0.004 * 11.0**2 / 57.7
    site = _site(236.7, 255.3, 50, 50, {5: 1.84, 7: 2.11}, limits=EU)
    return (
        hf.dataclasses.replace(
            site,
            net=net,
            poc_bus=hv,
            vn_kv=33.0,
            buses=[("MV", mv, 11.0, (r, math.sqrt(z * z - r * r)))],
            **over,
        ),
        r,
        math.sqrt(z * z - r * r),
    )


def test_the_plants_current_behind_the_transformer_is_judged_at_the_connection_point():
    site, r, x = _mv_site()
    d = hf.design(site)
    for k in d.rows["candidate"]:
        row = d.rows[d.rows["candidate"] == k].iloc[0]
        b = d.branches[d.branches["candidate"] == k]
        if (
            row["verdict"] == "reject"
            or len(b) != 1
            or b.iloc[0]["kind"] != "single-tuned"
        ):
            continue
        filt = hf.single_tuned(
            "MV", 11.0, row["q_mvar"], b.iloc[0]["h_n"], b.iloc[0]["quality"], 50.0
        )
        for c, f in hf.CORNERS:
            for s in np.linspace(236.7, 255.3, 50):
                for order, pct in {5: 1.84, 7: 2.11}.items():
                    h = order * f
                    y_t = 1.0 / (r * math.sqrt(h) + 1j * h * x)
                    y = np.array(
                        [
                            [y_t + s / (1j * h * 11.0**2), -y_t],
                            [-y_t, y_t + 1.0 / _branch_z(filt.at_corner(c), h)],
                        ]
                    )
                    u = (
                        pct * 50 / 11.0**2 * np.abs(np.linalg.inv(y)[0])
                    )  # current at the PoC, at the MV bus
                    assert max(u) <= EU.orders_pct[order] * (1 + 1e-6), (
                        row["q_mvar"],
                        c,
                        f,
                        s,
                        order,
                    )
    small = d.rows[
        (d.rows["q_mvar"].round(3) == 5.0) & (d.rows["kind"] == "single-tuned")
    ]
    assert len(small) and (small["voltage_verdict"] == "fail").all()


def test_the_current_is_judged_with_the_plant_on_either_side_of_the_transformer():
    """GridSpine review of E6-02: 2 Mvar passed with the plant at the filter's bus and failed at the PoC."""
    site, r, x = _mv_site(i_l_mva=20.0, limits=hm.Limits(thd_pct=90.0))
    spec = {5: 1.84, 7: 2.11}
    scale = {
        h: p * 50 / 20 for h, p in spec.items()
    }  # % of the unit's 50 MVA as % of I_L

    def worst(b, entry):
        filt = hf.single_tuned("MV", 11.0, b["q_mvar"], b["h_n"], b["quality"], 50.0)
        found = 0.0
        for c, f in hf.CORNERS:
            h = np.array(list(spec)) * f
            z_f = np.array([_branch_z(filt.at_corner(c), o) for o in h])
            z_tr = r * np.sqrt(h) + 1j * h * x
            into = z_f + (z_tr if entry == "PoC" else 0.0)
            for s in np.linspace(236.7, 255.3, 60):
                share = np.abs(into / (z_f + z_tr + 1j * h * 11.0**2 / s))
                pct = share * np.array(list(scale.values()))
                found = max(found, pct.max() / 4.0, _rss(dict(enumerate(pct))) / 5.0)
        return found

    d = hf.design(site)
    only_at_the_poc = 0
    for row in d.rows.to_dict("records"):
        b = d.branches[d.branches["candidate"] == row["candidate"]]
        if len(b) != 1 or b.iloc[0]["kind"] != "single-tuned":
            continue
        at_mv, at_poc = worst(b.iloc[0], "MV"), worst(b.iloc[0], "PoC")
        if max(at_mv, at_poc) > 1 + 1e-6:
            assert row["tdd_verdict"] == "fail" and row["verdict"] == "reject"
        if at_mv < 1 < at_poc:
            only_at_the_poc += 1
            assert "entering at the PoC" in row["blocking"]
    assert only_at_the_poc
    chosen = d.rows[d.rows["verdict"] == "chosen"]
    assert (chosen["q_mvar"] > 2.0 + 1e-9).all()


def test_a_pass_without_a_measured_background_says_so():
    clean = {5: 0.5, 7: 0.3}
    for spec, verdict in ((None, "chosen"), (clean, hf.NO_FILTER_NEEDED)):
        rows = hf.design(_site(500, 900, 47, 20, spec)).rows
        (note,) = rows.loc[rows["verdict"] == verdict, "note"]
        assert hf.NO_BACKGROUND in note
        assert rows["note"].str.contains(hf.NO_BACKGROUND, regex=False).sum() == 1
    row = hf.design(
        _site(500, 900, 47, 20, clean, background_pct={5: 0.1, 7: 0.1})
    ).rows.iloc[0]
    assert row["verdict"] == hf.NO_FILTER_NEEDED and hf.NO_BACKGROUND not in row["note"]


def test_a_minimum_on_a_row_edge_is_held_to_the_row_below():
    # Isc/IL exactly 20 at 800 MVA: "<= 20" is the row with 5 % TDD
    rows = hf.design(_site(800, 1500, 40, 20)).rows
    small = rows[rows["q_mvar"].round(2) == 12.0]
    assert len(small) and "chosen" not in set(small["verdict"])


VERDICTS = ["tdd_verdict", "voltage_verdict", "resonance_verdict", "duty_verdict"]


def test_an_assumed_lowest_level_passes_nothing():
    clean = _site(500, 900, 47, 20, {5: 0.5, 7: 0.3}, sk_min_stated=False)
    row = hf.design(clean).rows.iloc[0]
    assert row["verdict"] == hf.NOT_EVALUATED and hf.NO_SK_MIN in row["note"]
    rows = hf.design(_site(500, 900, 47, 20, sk_min_stated=False)).rows
    assert not {"pass", "clear"} & set(rows[VERDICTS].to_numpy().ravel())
    assert rows["sk_min_mva"].isna().all() and set(rows["sk_max_mva"]) == {900.0}


@pytest.mark.parametrize(
    "ends, over",
    [((900, 900), {"sk_min_stated": False}), ((500, 500), {"stated": False})],
)
def test_an_assumed_level_fails_nothing_and_a_stated_one_does(ends, over):
    """With one end assumed a set fails where it fails at the stated end alone, and nowhere else."""
    got = hf.design(_site(500, 900, 47, 20, **over)).rows["verdict"]
    alone = hf.design(_site(*ends, 47, 20)).rows["verdict"]
    assert list(got == "reject") == list(alone == "reject")
    assert set(got) == {"reject", "unknown"}


def test_with_neither_end_stated_nothing_passes_or_fails():
    rows = hf.design(_site(500, 900, 47, 20, stated=False, sk_min_stated=False)).rows
    assert set(rows["verdict"]) == {"unknown"} == set(rows[VERDICTS].to_numpy().ravel())
    over = rows["blocking"] != ""
    assert over.any() and not over.all()  # the figures stay, the verdict does not
    assert list(rows["note"].str.contains(hf.LEVEL_OPEN, regex=False)) == list(over)
    assert rows["not_judged"].str.contains(hf.NO_SK_BOTH, regex=False).all()


def test_two_equal_stated_ends_are_one_level():
    assert set(hf.design(_site(500, 500, 47, 20)).rows["not_judged"]) == {""}


def test_the_voltage_is_judged_when_no_current_standard_is_named():
    site = _site(250, 300, 40, 40, {5: 3.9, 7: 2.0}, limits=EU)
    site.standard = None
    rows = hf.design(site).rows
    assert "chosen" not in set(rows["verdict"]) and "fail" in set(
        rows["voltage_verdict"]
    )
    assert (rows.loc[rows["voltage_verdict"] == "fail", "verdict"] == "reject").all()
    assert set(rows["spectrum"]) == {hf.VENDOR_SPECTRUM}


def test_a_plant_over_the_limit_by_itself_is_not_blamed_on_the_background():
    over = {"limits": EU, "background_pct": {5: 2.1, 7: 0.1}}
    rows = hf.design(_site(250, 300, 40, 40, {5: 3.9, 7: 0.1}, **over)).rows
    assert "harmonic voltage over the limit at order 5" in rows.iloc[0]["trigger"]


def test_an_order_without_a_planning_level_is_open_and_no_crash():
    limits = hm.Limits(orders_pct={5: 2.0})
    row = hf.design(_site(500, 900, 47, 20, {14: 0.1}, limits=limits)).rows.iloc[0]
    assert row["verdict"] == hf.NOT_EVALUATED
    assert hf.NO_ORDER_LIMIT.format(orders="14") in row["note"]


def test_a_maximum_nobody_stated_fails_nothing():
    # the scan's max case would put the bank's resonance at h 5.1; at the known 400 MVA it is at 4.47
    site = _site(400, 572, 47, 20, {5: 0.1}, bank=20.0, stated=False)
    row = hf.design(site).rows.iloc[0]
    assert row["verdict"] == hf.NOT_EVALUATED and hf.NO_SK_MAX in row["note"]


def test_the_current_of_a_branch_by_hand():
    z_set, z_branch, z_tr = 1.0 - 4.0j, 2.0 - 8.0j, 0.1 + 0.5j
    terms = rg.fr.Terms(np.array([z_set]), z_tr, [5.0], VN)
    factor = np.array([abs(z_set / z_branch)])
    parts = rg.branch_current_parts(terms, factor, [5], {5: 2.0}, {5: 3.0}, VN)
    for sk in (300.0, 900.0):
        z_s = z_tr + 5j * VN**2 / sk
        plant = 2.0 / (math.sqrt(3) * VN) * abs(z_s / (z_set + z_s))  # kA from 2 MVA
        behind = 0.03 * VN / math.sqrt(3) / abs(z_set + z_s)  # kV over ohm
        got = [float((k * getattr(t, name)(1 / sk)[0])[0]) for t, name, k in parts]
        assert got == pytest.approx([plant * factor[0], behind * factor[0]])
        # the largest over a range of one level is the sum there
        assert rg.largest_currents(parts, sk, sk) == pytest.approx([sum(got)])


def test_the_reason_names_what_uses_most_of_its_limit():
    def said(limits, total, v):
        at = lambda sk: np.array(v)  # noqa: E731
        return rg._describe([5, 7], limits, total, at, ("current", "TDD"))(100.0)

    assert said([4.0, 4.0], 5.0, [3.9, 1.0])["order"] == 5
    assert "TDD" in said([4.0, 4.0], 5.0, [3.4, 3.4])["text"]
    assert "TDD" in said([None, None], 5.0, [1.0, 1.0])["text"]
    assert said([None, None], None, [1.0, 1.0]) == {}
    assert said([0.0, 4.0], None, [0.1, 1.0])["order"] == 5  # a limit of 0
    assert said([0.0, 4.0], None, [0.0, 1.0])["order"] == 7


def _spy(monkeypatch, name):
    """``[(arguments, result)]`` of every call of ``filter_range``'s function ``name`` from here on."""
    calls, real = [], getattr(rg, name)
    while hasattr(real, "real"):  # not a spy on a spy
        real = real.real

    def spy(*args):
        calls.append((args, real(*args)))
        return calls[-1][1]

    spy.real = real
    monkeypatch.setattr(rg, name, spy)
    return calls


def _with_a_set(monkeypatch, *found):
    """The path of the resonances with a set in; without one there is none."""
    monkeypatch.setattr(
        hf,
        "_sweep",
        lambda *a, filters=None, **k: found if filters else ("clear", "", None),
    )


def test_a_resonance_between_the_ends_holds_a_set_back(monkeypatch):
    _with_a_set(monkeypatch, "flag", "the path over order 5", 5)
    d = hf.design(_site(500, 700, 47, 20))
    assert d.chosen is None and set(d.rows["verdict"]) == {"reject"}
    clear_ends = ~d.rows["blocking"].str.contains(" resonance at h ")
    assert clear_ends.any()
    said = d.rows.loc[clear_ends, "blocking"].str.contains("the path over order 5")
    assert said.all()


def test_a_resonance_that_cannot_be_followed_passes_no_set(monkeypatch):
    _with_a_set(monkeypatch, "unknown", "lost", None)
    d = hf.design(_site(500, 700, 47, 20))
    assert d.chosen is None and "unknown" in set(d.rows["verdict"])
    assert not {"pass", "clear"} & set(d.rows["resonance_verdict"])
    close = hf.TOO_CLOSE.format(limit="resonance clearance")
    assert d.rows["not_judged"].str.contains(close, regex=False).any()
    # nothing to follow without a stated maximum, which has its own words
    _with_a_set(monkeypatch, "unknown", "", None)
    rows = hf.design(_site(500, 700, 47, 20)).rows
    assert not rows["not_judged"].fillna("").str.contains(close, regex=False).any()


def test_with_a_source_missing_only_what_it_cannot_mend_rejects(monkeypatch):
    _with_a_set(monkeypatch, "flag", "the path over order 5", 5)
    site = _site(500, 700, 47, 20)
    site.units = pd.concat(
        [
            site.units,
            site.units.assign(unit="other", harmonic_spectrum=[{}], rated_mva=5.0),
        ],
        ignore_index=True,
    )
    rows = hf.design(site).rows
    over = (rows[["tdd_verdict", "voltage_verdict", "duty_verdict"]] == "fail").any(
        axis=1
    )
    assert over.any() and not over.all()
    assert set(rows.loc[over, "verdict"]) == {"reject"}
    assert set(rows.loc[~over, "verdict"]) == {"unknown"}


def test_a_duty_the_range_cannot_settle_is_not_judged(monkeypatch):
    def settled(value, upper):
        w = rg.fr.Worst(value, 500.0, upper)
        monkeypatch.setattr(rg, "duty_use", lambda *a: w)
        monkeypatch.setattr(hf, "duty", lambda *a, **k: {"over": ["here"]})
        bound = {"over": ["v_rms"], "v": 1.0}
        parts = [(rg.fr.Terms([1j], 0.0, [5], VN), "admittance", [1.0])]
        return hf._duty_over_range(None, parts, [5], 1, 1, None, 400, 600, bound)

    assert settled(0.99, 1.01) == ({"over": [], "v": 1.0}, False)
    assert settled(1.01, 1.02) == ({"over": ["here"]}, True)


def test_generation_named_either_way_holds_the_strictest_row(monkeypatch):
    def strictest(column=None, **over):
        site = _site(500, 700, 47, 20, **over)
        if column is not None:
            site.units["generation"] = column
        seen = _spy(monkeypatch, "current")
        hf.design(site)
        return {args[-1] for args, _ in seen}

    genset = ({"component": "Generator", "unit": "genset"},)
    assert strictest() == strictest(column=False) == {False}
    assert strictest(generation=genset) == strictest(column=True) == {True}


@pytest.mark.parametrize(
    "limits, i_h, background, bank, orders, alone",
    [
        # the voltage of the 5th is about 1 % per MVA at 500 MVA, of the 7th 1.4 %
        ({"thd_pct": 2.0}, {5: 1.5}, {7: 1.6}, None, [5], []),  # the two together
        ({"thd_pct": 2.0}, {5: 1.0, 7: 0.9}, {5: 1.6}, None, [7], []),
        ({"thd_pct": 2.0}, {5: 0.5}, {7: 3.0}, None, [], ["THD"]),  # not the plant
        ({"thd_pct": 2.0}, {5: 3.0}, {7: 3.0}, None, [5], ["THD"]),  # each by itself
        ({"thd_pct": 2.0}, {}, {3: 0.5}, 55.0, [], []),  # no plant to filter
        ({"thd_pct": 1.0}, {5: 1.5, 7: 0.2}, {}, None, [5], []),  # the larger voltage
        # the background is over by itself: only a plant that is too asks for a filter
        ({"orders_pct": {5: 2.0}}, {5: 0.5}, {5: 3.0}, None, [], ["order 5"]),
        ({"orders_pct": {5: 2.0}}, {5: 2.5}, {5: 3.0}, None, [5], ["order 5"]),
        # ... named itself, not the plant's largest voltage, which is under its limit
        ({"orders_pct": LOOSE_7}, {5: 2.5, 7: 3.0}, {5: 3.0}, None, [5], ["order 5"]),
        ({"orders_pct": LOOSE_7}, {5: 1.5, 7: 3.0}, {5: 1.6}, None, [5], []),
        # over by itself is not "lifted by the site's own bank"
        ({"orders_pct": {3: 2.0}}, {7: 0.01}, {3: 3.0}, 55.0, [], ["order 3"]),
        # an order the site's own bank lifts is no reason to filter the plant's
        ({"orders_pct": {3: 2.0, 7: 5.0}}, {7: 0.01}, {3: 0.5}, 55.0, [], []),
        # the order over its limit, not the one with the largest voltage
        ({"orders_pct": {5: 2.0, 7: 9.0}}, {5: 2.5, 7: 3.0}, {}, None, [5], []),
    ],
)
def test_which_orders_ask_for_a_filter(limits, i_h, background, bank, orders, alone):
    site = _site(
        495,
        505,
        47,
        20,
        limits=hm.Limits(**limits),
        background_pct=background,
        bank=bank,
    )
    before = hf._voltage_before(
        site, rg.SiteImpedance(site.net, site.poc_bus), i_h, 505.0
    )
    assert before["verdict"] == "fail"
    assert (before["orders"], before["background"]) == (orders, alone)
    own_bank = bank is not None and "orders_pct" in limits and not alone
    assert before["amplified"] == (["order 3"] if own_bank else [])


def test_an_order_counts_as_over_against_its_own_limit():
    flat = [("none", rg.fr.Terms(np.full(2, 1e9 + 0j), 0.0, [5, 11], VN), [np.ones(2)])]
    limits = hm.Limits(orders_pct={5: 2.0, 11: 0.5})

    def over(i_h):
        return rg.voltage(flat, [5, 11], i_h, {}, limits, "iec", 500.0, 500.0)[1]

    assert over({5: 1.5}) == []  # 1.5 % of 2 %
    assert over({5: 1.5, 11: 0.35}) == [11]  # 0.77 % of 0.5 %


def test_a_small_bank_of_the_site_is_seen_and_none_is_an_open_end():
    def ohm(**over):
        site = _site(500, 900, 47, 20, **over)
        ((_, terms, _),) = rg.SiteImpedance(site.net, site.poc_bus).terms([5])[-1:]
        return abs(terms.z_f[0])

    assert ohm(bank=0.01) == pytest.approx(VN**2 / (5 * 0.01), rel=1e-6)
    assert ohm() > 1e6


def test_the_orders_move_with_the_systems_frequency():
    def verdict(h_r):
        return rg.swept_resonances(lambda z: {"a": [h_r]}, [10], 1.1, 0.5, 0.1, 50.0)[0]

    assert [verdict(h) for h in (10.0, 10.8, 11.2, 12.0)] == [
        "clear",
        "flag",
        "flag",
        "clear",
    ]


def test_the_duty_alone_rejects_a_set_with_a_source_missing(monkeypatch):
    monkeypatch.setattr(hf, "DUTY_LIMITS", dict.fromkeys(hf.DUTY_LIMITS, 1e-6))
    site = _site(500, 700, 47, 20)
    other = site.units.assign(unit="other", harmonic_spectrum=[{}], rated_mva=5.0)
    site.units = pd.concat([site.units, other], ignore_index=True)
    rows = hf.design(site).rows
    assert set(rows["duty_verdict"]) == {"fail"}
    assert set(rows["verdict"]) == {"reject"}


def test_each_step_between_the_fault_levels_scans_its_own_grid(monkeypatch):
    site = _site(400, 720, 47, 20, {5: 0.1}, bank=20.0)
    base = hs.impedance_scan(site.net, site.poc_bus, site.cases, spectrum_orders=[5])
    scans = []
    monkeypatch.setattr(rg, "swept_resonances", lambda scan, *a: scans.append(scan))
    hf._sweep(site, [5], 0.5, 1.0, known=base)
    hf._sweep(site, [5], 0.5, 1.0)
    ohm_weak, ohm_strong = 1.0 / 400, 1.1 / 720  # c / S, per kV squared
    for z in (0.0, 0.25, 0.5, 1.0):
        # the bank and the grid cancel where h^2 = 1 / (Q c / S)
        h = math.sqrt(1 / (20 * (ohm_weak + z * (ohm_strong - ohm_weak))))
        for scan in scans:
            ((peak,),) = scan(z).values() if len(scan(z)) == 1 else [scan(z)["C1=1/1"]]
            assert peak == pytest.approx(h, abs=0.03)


def test_each_step_between_the_fault_levels_has_its_own_resistance(monkeypatch):
    site = _site(400, 720, 47, 20, {5: 0.1})
    site.cases = {"max": (720, 0.1), "min": (400, 0.5)}
    real, grids = hs.impedance_scan, []

    def scan(net, bus, cases, **k):
        grids.append(cases["max"])
        return real(net, bus, cases, **k)

    monkeypatch.setattr(hs, "impedance_scan", scan)
    monkeypatch.setattr(rg, "swept_resonances", lambda at, *a: [at(0.25), at(0.75)])
    hf._sweep(site, [5], 0.5, 1.0)
    assert [rx for _, rx in grids] == pytest.approx([0.4, 0.2])


def test_the_set_behind_a_transformer_is_judged_through_it(monkeypatch):
    site, r, x = _mv_site()
    seen = _spy(monkeypatch, "current")
    hf.design(site)
    through = [args[0] for args, _ in seen if abs(args[0].z_tr).any()]
    assert through
    for terms in through:
        z = r * np.sqrt(terms.hs) + 1j * terms.hs * x
        assert terms.z_tr == pytest.approx(z)


def test_the_voltage_shown_is_the_nominal_sets(monkeypatch):
    seen = _spy(monkeypatch, "voltage")
    rows = hf.design(_site(500, 700, 47, 20)).rows
    # two calls before any set; then each set's corners, the nominal one first
    corners = len(hf.branch_corners(int(rows.iloc[0]["branches"])))
    shown = [found.value for _, (found, _) in seen[2 : 2 + corners]]
    row = rows.iloc[0]
    assert row["u_h_pct"] == shown[0] != shown[-1]
    assert (row["u_order"], row["u_limit_pct"]) == ("THD", 90.0)
    # each corner's frequency moves the orders the impedances see
    seen_at = [args[0][0][1].hs[0] for args, _ in seen[2 : 2 + corners]]
    factors = [f for _, f, _ in hf.branch_corners(int(row["branches"]))]
    assert seen_at == pytest.approx([5 * f for f in factors])
    assert len(set(factors)) > 1
    limits = hm.Limits(orders_pct={5: 6.0, 7: 5.0, 11: 3.5, 13: 3.0})
    named = hf.design(_site(500, 700, 47, 20, limits=limits)).rows.iloc[0]
    assert limits.orders_pct[named["u_order"]] == named["u_limit_pct"]


def test_a_voltage_too_close_to_its_limit_is_no_all_clear(monkeypatch):
    def note(**found):
        monkeypatch.setattr(
            hf, "_voltage_before", lambda *a: {**hf.NO_VOLTAGE, **found}
        )
        site = _site(5000, 9000, 40, 1, {5: 0.5}, limits=EU)
        return hf.design(site).rows.iloc[0]

    close = hf.TOO_CLOSE.format(limit="harmonic voltage limit")
    row = note(text="harmonic voltage close to it")
    assert row["verdict"] == hf.NOT_EVALUATED and close in str(row["note"])
    assert close not in str(note()["note"])


@pytest.mark.parametrize("said", ["lost", ""])
def test_a_resonance_that_cannot_be_followed_is_no_all_clear(monkeypatch, said):
    monkeypatch.setattr(hf, "_sweep", lambda *a, **k: ("unknown", said, None))
    row = hf.design(_site(5000, 9000, 40, 1, {5: 0.5}, limits=EU)).rows.iloc[0]
    close = hf.TOO_CLOSE.format(limit="resonance clearance")
    # without a reason there was nothing to follow: no maximum is stated, which has its own words
    assert (close in str(row["note"])) == bool(said)


def test_the_duty_over_the_range_is_asked_only_where_it_can_matter(monkeypatch):
    calls = []

    def undecided(b, parts, hs_f, f, nominal, c2_rating, lo, hi, bound):
        calls.append((bound["over"], lo, hi))
        return {**bound, "over": []}, False

    monkeypatch.setattr(hf, "_duty_over_range", undecided)
    rows = hf.design(_site(400, 900, 47, 40)).rows
    assert calls and all(over and lo < hi for over, lo, hi in calls)
    close = hf.TOO_CLOSE.format(limit="capacitor duty limit")
    open_ = rows["not_judged"].str.contains(close, regex=False)
    assert open_.any() and set(rows.loc[open_, "duty_verdict"]) == {"unknown"}
    calls.clear()
    hf.design(_site(500, 500, 47, 40))
    assert not calls  # one level has nothing to search


def test_the_duty_at_one_level_takes_both_capacitors_and_the_scaled_currents(
    monkeypatch,
):
    at, asked = [], []

    def duty(b, currents, *a, **k):
        at.append(currents)
        return {"over": [], "c2_v_rms_ratio": 3 * hf.DUTY_LIMITS["v_rms_ratio"]}

    def duty_use(ratios_of, parts, lo, hi):
        asked.append(ratios_of([1.0]))
        return rg.fr.Worst(0.5, 500.0, 0.5)

    monkeypatch.setattr(hf, "duty", duty)
    monkeypatch.setattr(rg, "duty_use", duty_use)
    terms = rg.fr.Terms([2j], 0.0, [5], VN)
    parts = [(terms, "admittance", [3.0]), (terms, "filter_share", [4.0])]
    hf._duty_over_range(None, parts, [5], 1, 1, None, 400, 600, {})
    assert asked == [pytest.approx(3.0)]  # the second capacitor's share of its limit
    z_s = 5 * VN**2 / 500.0
    assert at[-1][5] == pytest.approx((3.0 + 4.0 * z_s) / (2.0 + z_s))


def test_a_resonance_the_scan_already_flags_is_named_once():
    # a 20 Mvar bank resonates at sqrt(500/20) = 5.0
    site = _site(500, 510, 47, 20, {5: 0.1}, bank=20.0)
    trigger = hf.design(site).rows.iloc[0]["trigger"]
    assert "resonance" in trigger and "over the fault levels" not in trigger
