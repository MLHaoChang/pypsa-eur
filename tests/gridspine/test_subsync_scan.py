# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The sub-synchronous impedance scan (grid-compliance GC-08, TRGC 20)."""

import math

import numpy as np
import pandapower as pp
import pytest

from gridspine.schema.contracts import ContractError
from gridspine.static import harmonic_scan as hs
from gridspine.static import subsync_scan as ss

# 110 kV, S_sc 1210 MVA with R/X 0 and c = 1 (normal case): X_grid = 110^2 / 1210 = 10 ohm.
# The line adds 0.5 + j40 ohm, so the loop reactance at f0 is 50 ohm.
X_LOOP = 50.0
CASE = {"normal": (1210.0, 0.0)}


def _radial(f_hz=50):
    net = pp.create_empty_network(sn_mva=100, f_hz=f_hz)
    b0, b1, b2 = (pp.create_bus(net, vn_kv=110.0) for _ in range(3))
    pp.create_ext_grid(
        net, b0, s_sc_max_mva=1210.0, s_sc_min_mva=1210.0, rx_max=0.0, rx_min=0.0
    )
    pp.create_line_from_parameters(
        net,
        b0,
        b1,
        length_km=1.0,
        r_ohm_per_km=0.5,
        x_ohm_per_km=40.0,
        c_nf_per_km=0.0,
        max_i_ka=1.0,
    )
    return net, b1, b2


def _series(kinds):
    return kinds[kinds["kind"] == ss.SERIES]


@pytest.mark.parametrize(
    ("k", "f_er"), [(0.3, 27.386127875), (0.5, 35.355339059), (0.7, 41.833001327)]
)
@pytest.mark.parametrize("df", [0.1, 1.0])
def test_series_capacitor_resonance_at_f0_sqrt_k(k, f_er, df):
    net, b1, b2 = _radial()
    study = ss.subsync_scan(net, b2, CASE, series_caps=[(b1, b2, k * X_LOOP)], df=df)
    res = _series(study.resonance)
    assert len(res) == 1
    assert abs(res["f_er_hz"].iloc[0] - f_er) <= df
    assert res["f_comp_hz"].iloc[0] == pytest.approx(50.0 - res["f_er_hz"].iloc[0])
    assert res["r_ohm"].iloc[0] == pytest.approx(0.5, abs=1e-9)
    assert res["verdict"].iloc[0] == "check"
    assert ss.NO_MODES in res["note"].iloc[0]


def test_scan_range_and_constant_r():
    net, b1, b2 = _radial()
    study = ss.subsync_scan(net, b2, CASE, series_caps=[(b1, b2, 25.0)], df=1.0)
    assert study.scan["f_hz"].iloc[0] == 5.0
    assert study.scan["f_hz"].iloc[-1] == 45.0
    assert len(study.scan) == 41
    # no skin term below f0: R stays the line's 0.5 ohm; X = 50 h - 25 / h
    assert np.allclose(study.scan["r_ohm"], 0.5)
    h = study.scan["f_hz"].to_numpy() / 50.0
    assert np.allclose(study.scan["x_ohm"], X_LOOP * h - 25.0 / h)
    assert set(study.scan["label"]) == {"screening; binding answer is the EMT study"}


def test_no_series_capacitor_not_evaluated_never_clear():
    net, _, b2 = _radial()
    pp.create_line_from_parameters(
        net,
        1,
        b2,
        length_km=1.0,
        r_ohm_per_km=0.1,
        x_ohm_per_km=1.0,
        c_nf_per_km=0.0,
        max_i_ka=1.0,
    )
    study = ss.subsync_scan(net, b2, CASE, torsional_modes={"G": [20.0]})
    res = _series(study.resonance)
    assert res["f_er_hz"].isna().all()
    assert list(res["verdict"]) == ["not evaluated"]
    assert ss.NO_SERIES_CAP in res["note"].iloc[0]
    assert "clear" not in set(study.resonance["verdict"])


def test_ssci_row_per_case_not_evaluated():
    net, b1, b2 = _radial()
    study = ss.subsync_scan(
        net,
        b2,
        {"max": (1210.0, 0.0), "min": (800.0, 0.1)},
        series_caps=[(b1, b2, 25.0)],
    )
    ssci = study.resonance[study.resonance["kind"] == ss.SSCI]
    assert list(ssci["case"]) == ["max", "min"]
    assert set(ssci["verdict"]) == {"not evaluated"}
    assert set(ssci["note"]) == {
        "not evaluated: converter damping not modelled; binding answer is the EMT study"
    }


def test_two_series_capacitors_on_parallel_paths_give_two_crossings():
    """Two series-LC paths in parallel: X has a zero for each path's resonance, with a pole between."""
    net = pp.create_empty_network(sn_mva=100, f_hz=50)
    g, a, b, poc = (pp.create_bus(net, vn_kv=110.0) for _ in range(4))
    pp.create_ext_grid(
        net, g, s_sc_max_mva=1e7, s_sc_min_mva=1e7, rx_max=0.0, rx_min=0.0
    )
    for bus, x in ((a, 40.0), (b, 60.0)):
        pp.create_line_from_parameters(
            net,
            g,
            bus,
            length_km=1.0,
            r_ohm_per_km=0.2,
            x_ohm_per_km=x,
            c_nf_per_km=0.0,
            max_i_ka=1.0,
        )
    study = ss.subsync_scan(
        net,
        poc,
        {"normal": (1e7, 0.0)},
        series_caps=[(a, poc, 0.2 * 40.0), (b, poc, 0.6 * 60.0)],
    )
    f = sorted(_series(study.resonance)["f_er_hz"])
    assert len(f) == 2
    # each path's own resonance, 50 sqrt(8/40) and 50 sqrt(36/60), where its series impedance vanishes
    assert abs(f[0] - 22.360680) <= ss.DF_HZ
    assert abs(f[1] - 38.729833) <= ss.DF_HZ


def test_torsional_margin_uses_complement():
    """
    f_er = 50 sqrt(0.5) = 35.355 Hz, complement 14.645 Hz. Modes 14.0 (G1) and 35.0 (G2): the
    complement is 0.645 Hz from G1's mode (clear at 0.5 Hz); f_er itself would be 0.355 Hz from G2's.
    """
    net, b1, b2 = _radial()
    study = ss.subsync_scan(
        net,
        b2,
        CASE,
        series_caps=[(b1, b2, 25.0)],
        torsional_modes={"G1": [14.0], "G2": [35.0]},
        clearance_hz=0.5,
    )
    row = _series(study.resonance).iloc[0]
    assert row["machine"] == "G1"
    assert row["mode_hz"] == 14.0
    assert row["margin_hz"] == pytest.approx(
        50.0 - 50.0 * math.sqrt(0.5) - 14.0, abs=0.01
    )
    assert row["verdict"] == "clear"
    assert not bool(row["assumed"])
    assert ss.NO_MODES not in row["note"]
    tight = ss.subsync_scan(
        net,
        b2,
        CASE,
        series_caps=[(b1, b2, 25.0)],
        torsional_modes={"G1": [14.0], "G2": [35.0]},
        clearance_hz=0.7,
    )
    assert _series(tight.resonance)["verdict"].iloc[0] == "flag"


def test_judge_states_and_edge():
    assert ss.judge(None, 1.0) == "check"
    assert ss.judge(1.0, 1.0) == "clear"
    assert ss.judge(0.999999, 1.0) == "flag"
    assert ss.judge(2.0, 1.0) == "clear"


def test_no_clearance_takes_default_assumed():
    net, b1, b2 = _radial()
    study = ss.subsync_scan(
        net, b2, CASE, series_caps=[(b1, b2, 25.0)], torsional_modes={"G": [14.0]}
    )
    row = _series(study.resonance).iloc[0]
    assert row["clearance_hz"] == 1.0
    assert bool(row["assumed"])
    assert ss.NO_CLEARANCE in row["note"]
    assert row["verdict"] == "flag"  # 0.645 Hz < 1.0 Hz
    marked = ss.subsync_scan(
        net,
        b2,
        CASE,
        series_caps=[(b1, b2, 25.0)],
        clearance_hz=0.5,
        clearance_assumed=True,
    )
    assert _series(marked.resonance)["assumed"].all()


def test_clearance_from_profile():
    assert ss.clearance_from_profile(None) == (None, [])
    v, cited = ss.clearance_from_profile(
        {
            "subsync_torsional_clearance_hz": {
                "value": 2.0,
                "clause": "TRGC 20",
                "source": "code",
            }
        }
    )
    assert (v, cited) == (
        2.0,
        [
            {
                "key": "subsync_torsional_clearance_hz",
                "clause": "TRGC 20",
                "source": "code",
            }
        ],
    )


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({"series_caps": [(1, 2, 0.0)]}, "needs Xc > 0"),
        ({"series_caps": [(1, 2, math.inf)]}, "Xc must be finite"),
        ({"series_caps": [(1, 99, 10.0)]}, "not between in-service buses"),
        ({"torsional_modes": {"G": [50.0]}}, r"must lie in \(0, 50.0\)"),
        ({"torsional_modes": {"G": [math.inf]}}, "torsional mode of G must be finite"),
        ({"clearance_hz": 0.0}, "clearance must be > 0"),
        ({"clearance_hz": math.inf}, "clearance must be finite"),
        ({"df": 0.0}, "need df > 0"),
    ],
)
def test_refuses(kw, reason):
    net, _, b2 = _radial()
    with pytest.raises(ContractError, match=reason):
        ss.subsync_scan(net, b2, CASE, **kw)


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ((0.0, 0.1), "needs S_sc > 0"),
        ((1000.0, -0.1), "R/X >= 0"),
        ((math.inf, 0.1), "S_sc of case x must be finite"),
        ((1000.0, None), "R/X of case x must be a number"),
    ],
)
def test_refuses_bad_case(case, reason):
    net, _, b2 = _radial()
    with pytest.raises(ContractError, match=reason):
        ss.subsync_scan(net, b2, {"x": case})


def test_refuses_low_f0():
    with pytest.raises(ContractError, match="f0 >= 10"):
        ss.frequencies(9.0)


def test_harmonic_scan_branches_promoted_without_change():
    assert hs._branches is hs.branches


# --- the network elements, each against an independent hand formula --------------------------

FS = np.array([10.0, 20.0, 30.0, 40.0])
H = FS / 50.0


def test_grid_c_and_rx_by_case():
    """Max case: X_grid = c Un^2 / S_sc / sqrt(1 + rx^2) = 1.1 * 10 / sqrt(1.01) ohm, R_grid = rx X_grid."""
    net, b1, b2 = _radial()
    xg = 1.1 * 10.0 / math.sqrt(1.01)
    z = ss.z_poc(net, b2, 1210.0, 0.1, FS, [(b1, b2, 25.0)], "max")
    assert np.allclose(z, (0.1 * xg + 0.5) + 1j * ((xg + 40.0) * H - 25.0 / H))


def test_z_poc_builds_its_own_branches():
    net, b1, b2 = _radial()
    study = ss.subsync_scan(net, b2, CASE, series_caps=[(b1, b2, 25.0)], df=10.0)
    z = ss.z_poc(net, b2, 1210.0, 0.0, study.scan["f_hz"].to_numpy(), [(b1, b2, 25.0)])
    assert np.allclose(z, study.scan["r_ohm"] + 1j * study.scan["x_ohm"])


def test_cable_charging_pi():
    """One pi line from the grid bus: B/2 at each end, B = 2 pi f0 C l (here 1e-3 S at f0)."""
    net = pp.create_empty_network(sn_mva=100, f_hz=50)
    g, poc = pp.create_bus(net, vn_kv=110.0), pp.create_bus(net, vn_kv=110.0)
    pp.create_ext_grid(
        net, g, s_sc_max_mva=1210.0, s_sc_min_mva=1210.0, rx_max=0.0, rx_min=0.0
    )
    c_nf = 1e-3 / (2 * math.pi * 50) * 1e9
    pp.create_line_from_parameters(
        net,
        g,
        poc,
        length_km=1.0,
        r_ohm_per_km=0.5,
        x_ohm_per_km=40.0,
        c_nf_per_km=c_nf,
        max_i_ka=1.0,
    )
    yc = 0.5j * H * 1e-3
    z0 = 1.0 / (1.0 / (1j * 10.0 * H) + yc)
    expect = 1.0 / (yc + 1.0 / (0.5 + 1j * 40.0 * H + z0))
    assert np.allclose(ss.z_poc(net, poc, 1210.0, 0.0, FS), expect)


@pytest.mark.parametrize("q_mvar", [-5.0, 5.0])
def test_shunt_bank_all_steps_in(q_mvar):
    """A bank of 2 steps of q (load convention) and 0.1 MW at the PoC: Y = (P - j Q h^+-1) / Un^2."""
    net, b1, b2 = _radial()
    pp.create_shunt(net, b2, q_mvar=q_mvar, p_mw=0.1, step=1, max_step=2)
    q = 2 * q_mvar
    yb = (0.2 - 1j * q * (H if q < 0 else 1.0 / H)) / 110.0**2
    zs = 0.5 + 1j * (X_LOOP * H - 25.0 / H)
    assert np.allclose(
        ss.z_poc(net, b2, 1210.0, 0.0, FS, [(b1, b2, 25.0)]), 1.0 / (1.0 / zs + yb)
    )


def test_elements_off_the_poc_are_left_out():
    """An island with its own grid and line, and lines to an out-of-service bus, change nothing."""
    net, b1, b2 = _radial()
    base = ss.z_poc(net, b2, 1210.0, 0.0, FS, [(b1, b2, 25.0)])
    i1, i2 = pp.create_bus(net, vn_kv=110.0), pp.create_bus(net, vn_kv=110.0)
    pp.create_ext_grid(
        net, i1, s_sc_max_mva=500.0, s_sc_min_mva=500.0, rx_max=0.1, rx_min=0.1
    )
    pp.create_line_from_parameters(
        net,
        i1,
        i2,
        length_km=1.0,
        r_ohm_per_km=1.0,
        x_ohm_per_km=5.0,
        c_nf_per_km=0.0,
        max_i_ka=1.0,
    )
    off = pp.create_bus(net, vn_kv=110.0, in_service=False)
    for a, b in ((b2, off), (off, b2)):
        pp.create_line_from_parameters(
            net,
            a,
            b,
            length_km=1.0,
            r_ohm_per_km=1.0,
            x_ohm_per_km=5.0,
            c_nf_per_km=0.0,
            max_i_ka=1.0,
        )
    assert np.allclose(ss.z_poc(net, b2, 1210.0, 0.0, FS, [(b1, b2, 25.0)]), base)
    with pytest.raises(ContractError, match="not between in-service buses"):
        ss.z_poc(net, b2, 1210.0, 0.0, FS, [(off, b2, 25.0)])


def test_refuses_poc_out_of_service_and_no_grid():
    net, b1, b2 = _radial()
    net.bus.loc[b2, "in_service"] = False
    with pytest.raises(ContractError, match="PoC bus .* is not an in-service bus"):
        ss.z_poc(net, b2, 1210.0, 0.0, FS)
    net, b1, b2 = _radial()
    net.ext_grid["in_service"] = False
    with pytest.raises(ContractError, match="no path to the grid"):
        ss.z_poc(net, b2, 1210.0, 0.0, FS, [(b1, b2, 25.0)])


def test_crossings_at_a_scan_point_counted_once_and_interpolated():
    fs = np.array([1.0, 2.0, 3.0])
    assert ss.crossings(fs, np.array([1 - 1j, 3 + 0j, 5 + 1j])) == [(2.0, 3.0)]
    assert ss.crossings(fs, np.array([1 - 1j, 3 + 1j, 5 + 3j])) == [(1.5, 2.0)]
    assert ss.crossings(fs, np.array([1 + 1j, 3 - 1j, 5 - 3j])) == []


def test_lowest_f0_scans_one_point_and_mode_at_zero_refused():
    assert list(ss.frequencies(10.0)) == [5.0]
    net, _, b2 = _radial()
    with pytest.raises(ContractError, match="must lie in"):
        ss.subsync_scan(net, b2, CASE, torsional_modes={"G": [0.0]})


def test_long_line_note_judged_at_f0():
    """The lumped-pi note is about the scanned range (up to f0), not the harmonic range."""
    net, b1, b2 = _radial()
    net.line["c_nf_per_km"] = 10.0
    net.line["length_km"] = (
        5.0  # past 0.4 of a quarter wave at the harmonic top, far short at f0
    )
    assert ss.subsync_scan(net, b2, CASE, series_caps=[(b1, b2, 25.0)]).notes == [
        ss.NO_MACHINES
    ]
    net.line["length_km"] = 2000.0
    study = ss.subsync_scan(net, b2, CASE, series_caps=[(b1, b2, 25.0)])
    assert len(study.notes) == 2 and "quarter wavelength at 50 Hz" in study.notes[1]
    assert all(
        study.notes[1] in n
        for n in study.resonance.loc[study.resonance["kind"] == ss.SERIES, "note"]
    )


def test_a_grid_on_another_island_is_not_the_poc_grid():
    net, b1, b2 = _radial()
    net.ext_grid["in_service"] = False
    i1 = pp.create_bus(net, vn_kv=110.0)
    pp.create_ext_grid(
        net, i1, s_sc_max_mva=500.0, s_sc_min_mva=500.0, rx_max=0.1, rx_min=0.1
    )
    with pytest.raises(ContractError, match="no path to the grid"):
        ss.z_poc(net, b2, 1210.0, 0.0, FS, [(b1, b2, 25.0)])


def test_a_series_capacitor_across_an_existing_branch_is_refused():
    net, b1, b2 = _radial()
    with pytest.raises(
        ContractError, match="already joining those buses; split the compensated line"
    ):
        ss.z_poc(net, b2, 1210.0, 0.0, FS, [(b1, b2, 25.0), (b2, b1, 10.0)])
    b0 = int(net.line.at[0, "from_bus"])
    with pytest.raises(ContractError, match="already joining those buses"):
        ss.z_poc(net, b2, 1210.0, 0.0, FS, [(b1, b0, 25.0)])


def test_every_series_row_says_machines_are_not_in_the_scan():
    assert ss.NO_MACHINES == (
        "synchronous machine impedance is not in the scan "
        "(the network's branches, banks and grid only)"
    )
    net, b1, b2 = _radial()
    res = _series(
        ss.subsync_scan(net, b2, CASE, series_caps=[(b1, b2, 25.0)]).resonance
    )
    assert len(res) == 1 and ss.NO_MACHINES in res["note"].iloc[0]
    res = _series(ss.subsync_scan(net, b1, CASE).resonance)
    assert (
        list(res["verdict"]) == ["not evaluated"]
        and ss.NO_MACHINES in res["note"].iloc[0]
    )


def test_a_missing_normal_case_leads_the_series_note():
    """GC-08c item 1: the input the user can supply (the normal case) leads, before the TSP's data."""
    net, b1, _ = _radial()
    study = ss.subsync_scan(
        net, b1, CASE, torsional_modes={"G": [20.0]}, notes=[hs.NO_NORMAL]
    )
    note = _series(study.resonance)["note"].iloc[0]
    # the whole ordered list (GK A2 C5): the caller's note, the row's own, the limit, the scan's scope
    assert note.split("; ") == [
        hs.NO_NORMAL,
        ss.NO_SERIES_CAP,
        ss.NO_CLEARANCE,
        ss.NO_MACHINES,
    ]


def test_splitting_a_note_on_its_separator_never_cuts_the_assumed_value_notes():
    """GC-08c (GK A2 C2): the pack splits notes on "; ", so the limit notes are one clause each."""
    from gridspine.static import ssti_uif as su

    assert "; " not in ss.NO_CLEARANCE and "; " not in su.NO_THRESHOLD
    net, b1, b2 = _radial()
    note = _series(
        ss.subsync_scan(net, b2, CASE, series_caps=[(b1, b2, 25.0)]).resonance
    )["note"].iloc[0]
    assert ss.NO_CLEARANCE in note.split("; ")
    rows = su.screen(100.0, {"G": (50.0, 750.0)}, 1000.0)
    assert su.NO_THRESHOLD in rows["note"].iloc[0].split("; ")


def test_no_clearance_says_the_assumed_screening_value():
    """GC-08c item 2: the note names the value it assumed, never "demo default"."""
    assert ss.NO_CLEARANCE == (
        "the grid code sets no torsional clearance: 1 Hz is an assumed screening value"
    )
    assert "demo default" not in ss.NO_CLEARANCE


def test_out_of_band_modes_are_named_not_judged():
    """
    GC-08d: a mode below F_MIN_HZ or above f0 - F_MIN_HZ has its complement outside the scan, so a
    series resonance near it is never found; every series row and the screen's notes say so.
    """
    net, b1, b2 = _radial()
    study = ss.subsync_scan(
        net,
        b2,
        CASE,
        series_caps=[(b1, b2, 25.0)],
        torsional_modes={"G1": [14.0, 3.0], "G2": [46.0]},
        clearance_hz=0.5,
    )
    said = _said("G1 3 Hz, G2 46 Hz")
    assert ss.out_of_band_note({"G1": [14.0, 3.0], "G2": [46.0]}, 50.0) == said
    assert said in study.notes
    row = _series(study.resonance).iloc[0]
    assert row["note"].split("; ")[0] == said
    # the in-band mode would pass (margin 0.645 Hz > 0.5 Hz); the screen never passes on modes it did not see
    assert row["verdict"] == "check"
    assert math.isnan(row["margin_hz"])
    assert (row["machine"], row["mode_hz"]) == ("G1", 14.0)


@pytest.mark.parametrize(
    ("modes", "said"),
    [
        ({"G": [4.9]}, "G 4.9 Hz"),
        ({"G": [45.1]}, "G 45.1 Hz"),
    ],
)
def test_out_of_band_note_below_and_above_the_band(modes, said):
    net, b1, _ = _radial()
    study = ss.subsync_scan(net, b1, CASE, torsional_modes=modes)
    note = _series(study.resonance)["note"].iloc[0]
    assert note.split("; ") == [
        ss.NO_SERIES_CAP,
        _said(said),
        ss.NO_CLEARANCE,
        ss.NO_MACHINES,
    ]


def test_band_edges_are_in_band_and_a_flag_stays_a_flag():
    assert ss.out_of_band_note({"G": [5.0, 45.0]}, 50.0) == ""
    assert ss.out_of_band_note({}, 50.0) == ""
    assert ss.out_of_band_note({"G": [5.0, 45.0]}, 60.0) == ""
    assert ss.out_of_band_note({"G": [55.5]}, 60.0) == _said("G 55.5 Hz", "5-55 Hz")
    net, b1, b2 = _radial()
    kw = dict(series_caps=[(b1, b2, 25.0)], clearance_hz=0.7)
    flag = ss.subsync_scan(net, b2, CASE, torsional_modes={"G1": [14.0, 3.0]}, **kw)
    row = _series(flag.resonance).iloc[0]
    assert row["verdict"] == "flag" and row["margin_hz"] == pytest.approx(
        0.645, abs=0.01
    )
    assert ss.out_of_band_note({"G1": [3.0]}, 50.0) in row["note"].split("; ")
    inband = ss.subsync_scan(
        net,
        b2,
        CASE,
        torsional_modes={"G1": [14.0]},
        clearance_hz=0.5,
        series_caps=kw["series_caps"],
    )
    assert _series(inband.resonance)["verdict"].iloc[0] == "clear"
    assert not any("scan band" in n for n in inband.notes)


def _said(modes, band="5-45 Hz"):
    """GC-08d's note, pinned literally (GK A2 S5)."""
    return (
        f"torsional mode(s) {modes} not judged by the scan: it covers {band} only, "
        "so a series resonance whose complement lies at such a mode is not resolved"
    )


@pytest.mark.parametrize(
    ("f0", "inside", "outside"),
    [(50.0, [5.0, 45.0], [4.99, 45.01]), (60.0, [5.0, 55.0], [4.99, 55.01])],
)
def test_band_edges_are_inside_and_just_past_them_is_outside(f0, inside, outside):
    """GK A2 S1: F_MIN_HZ and f0 - F_MIN_HZ are scanned points, so a mode on either edge is judged."""
    hi = f"5-{f0 - 5:g} Hz"
    assert ss.out_of_band_note({"G": inside}, f0) == ""
    for f in outside:
        assert ss.out_of_band_note({"G": [*inside, f]}, f0) == _said(f"G {f:g} Hz", hi)
    assert ss.frequencies(f0)[0] == 5.0 and ss.frequencies(f0)[-1] == f0 - 5.0


@pytest.mark.parametrize("bad", [math.nan, math.inf, None, "x"])
def test_a_mode_that_is_not_a_finite_number_is_refused_never_in_band(bad):
    """GK A2 S1: a NaN or missing mode frequency is refused, never silently in-band."""
    net, _, b2 = _radial()
    with pytest.raises(ContractError, match="torsional mode of G"):
        ss.subsync_scan(net, b2, CASE, torsional_modes={"G": [14.0, bad]})


def test_an_out_of_band_mode_of_another_machine_still_turns_the_clear_to_check():
    """
    GK A2 S2: series rows are study-wide (one row per crossing seen from the PoC, judged on the nearest
    mode of any machine), so a mode of G2 outside the band holds G1's clear: the resonance near G2's mode is
    a different one the scan could not see, and G2 is on the same network.
    """
    net, b1, b2 = _radial()
    study = ss.subsync_scan(
        net,
        b2,
        CASE,
        series_caps=[(b1, b2, 25.0)],
        torsional_modes={"G1": [14.0], "G2": [3.0]},
        clearance_hz=0.5,
    )
    row = _series(study.resonance).iloc[0]
    assert (row["machine"], row["verdict"]) == ("G1", "check")
    assert row["note"].split("; ") == [_said("G2 3 Hz"), ss.NO_MACHINES]


def test_every_mode_in_band_keeps_masters_notes_and_rows():
    """GK A2 S3: with every mode in band the notes, rows and verdicts are master's, pinned literally."""
    net, b1, b2 = _radial()
    study = ss.subsync_scan(
        net,
        b2,
        CASE,
        series_caps=[(b1, b2, 25.0)],
        torsional_modes={"G1": [5.0, 14.0], "G2": [45.0]},
        clearance_hz=0.5,
    )
    assert study.notes == [ss.NO_MACHINES]
    rows = study.resonance
    assert list(rows["kind"]) == [ss.SERIES, ss.SSCI]
    assert list(rows["verdict"]) == ["clear", "not evaluated"]
    assert list(rows["note"]) == [ss.NO_MACHINES, ss.SSCI_NOTE]
    assert rows["margin_hz"].iloc[0] == pytest.approx(0.645, abs=0.01)
    bare = ss.subsync_scan(net, b1, CASE, torsional_modes={"G": [20.0]})
    assert list(bare.resonance["note"]) == [
        "; ".join([ss.NO_SERIES_CAP, ss.NO_CLEARANCE, ss.NO_MACHINES]),
        ss.SSCI_NOTE,
    ]


@pytest.mark.parametrize(("f0", "df"), [(50.0, 0.3), (60.0, 0.7), (50.0, 3.0)])
def test_a_step_that_misses_the_upper_band_edge_is_refused(f0, df):
    """
    GK A2 nit on #2300: the band's upper edge f0 - F_MIN_HZ must be a scanned point, or a mode between
    the last point and the edge would read in band yet never be scanned.
    """
    with pytest.raises(
        ContractError, match=r"df must divide f0 - 10 Hz so the scan ends"
    ):
        ss.frequencies(f0, df)


@pytest.mark.parametrize(
    ("f0", "df"), [(50.0, 0.1), (60.0, 0.1), (50.0, 1.0), (60.0, 0.25)]
)
def test_a_step_that_divides_the_band_ends_on_its_upper_edge(f0, df):
    assert ss.frequencies(f0, df)[-1] == pytest.approx(f0 - ss.F_MIN_HZ, abs=1e-9)
