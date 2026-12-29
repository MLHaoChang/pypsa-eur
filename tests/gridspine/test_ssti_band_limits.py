# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
DC study-chain 08: torsional bands and their power-oscillation limits (``ssti_uif.band_limits``).

Hand values, generic engineering only (SAGC-1). dP_lim = eps x S_i / (1 - SC_i / SC_tot)^2 = eps x S_plant / UIF_i:

* G1, S_i 12 MVA: case max SC_i 300 / SC_tot 400 -> share 0.25^2 = 0.0625, 0.01 x 12 / 0.0625 = 1.92 MW;
  case min SC_i 150 / SC_tot 250 -> 0.4^2 = 0.16, 0.01 x 12 / 0.16 = 0.75 MW (binds).
  A missing square would give 0.3 MW; S_plant (30) for S_i would give 1.875 MW.
* G2, S_i 5 MVA: SC_i 350 / SC_tot 400 -> 0.125^2 = 0.015625, 0.01 x 5 / 0.015625 = 3.2 MW.
"""

import math

import pandas as pd
import pytest

from gridspine.schema.contracts import ContractError
from gridspine.static import ssti_uif as su
from gridspine.static import subsync_scan as ss


def _row(
    machine,
    case,
    s_i,
    sc_i,
    sc_tot,
    role=su.ROLE_CONVERTER,
    verdict="clear",
    s_plant=30.0,
):
    uif = s_plant / s_i * (1 - sc_i / sc_tot) ** 2 if sc_tot > 0 else math.nan
    return {
        "bus": "b1",
        "role": role,
        "case": case,
        "c": 1.1,
        "machine": machine,
        "s_plant_mva": s_plant,
        "s_machine_mva": s_i,
        "sc_without_mva": sc_i,
        "sc_tot_mva": sc_tot,
        "uif": uif,
        "threshold": 0.1,
        "verdict": verdict,
    }


ROWS = pd.DataFrame(
    [
        _row("G1", "max", 12.0, 300.0, 400.0),
        _row("G1", "min", 12.0, 150.0, 250.0),
        _row(
            "G1", "max", 12.0, 0.0, 1000.0, role=su.ROLE_PCC
        ),  # PCC information row: never binds (0.12 MW)
        _row(
            "G1",
            "island max",
            12.0,
            0.0,
            0.0,
            role=su.ROLE_ISLAND,
            verdict="not evaluated",
        ),
        _row("G2", "max", 5.0, 350.0, 400.0),
        _row("G3", "max", 8.0, 400.0, 400.0),  # no fault infeed share: UIF 0
    ]
)


def _bands(modes, **kw):
    kw.setdefault("clearance_assumed", False)
    kw.setdefault("eps_pu", 0.01)
    return {
        (b["machine"], b["mode_hz"]): b for b in su.band_limits(ROWS, modes, 1.0, **kw)
    }


def test_hand_limits_on_two_gensets_of_different_ratings_and_shares():
    b = _bands({"G1": [12.5], "G2": [18.0]})
    g1, g2 = b["G1", 12.5], b["G2", 18.0]
    assert g1["limit_mw"] == pytest.approx(0.75, rel=1e-12)
    assert (g1["case"], g1["basis"], g1["s_machine_mva"], g1["s_plant_mva"]) == (
        "min",
        "uif",
        12.0,
        30.0,
    )
    assert g2["limit_mw"] == pytest.approx(3.2, rel=1e-12)
    # the same UIF the screen computes, term for term: dP_lim = eps x S_plant / UIF_i
    assert g1["uif"] == pytest.approx(su.uif(30.0, 12.0, 150.0, 250.0)[0], rel=1e-15)
    assert g1["limit_mw"] == pytest.approx(0.01 * 30.0 / g1["uif"], rel=1e-12)


def test_band_edges_are_the_mode_plus_minus_the_clearance_floored_at_zero():
    b = su.band_limits(ROWS, {"G1": [12.5, 0.4]}, 1.0, clearance_assumed=False)
    assert [(x["mode_hz"], x["f_lo_hz"], x["f_hi_hz"]) for x in b] == [
        (0.4, 0.0, 1.4),
        (12.5, 11.5, 13.5),
    ]


def test_uif_zero_gives_no_limit_and_a_missing_row_says_so():
    b = _bands({"G3": [10.0], "G9": [11.0]})
    assert (
        b["G3", 10.0]["limit_mw"],
        b["G3", 10.0]["basis"],
        b["G3", 10.0]["note"],
    ) == (None, "no_share", su.NO_SHARE)
    assert (
        b["G9", 11.0]["limit_mw"],
        b["G9", 11.0]["basis"],
        b["G9", 11.0]["note"],
    ) == (None, "no_row", su.NO_ROW)


@pytest.mark.parametrize(
    "field,value,name",
    [
        ("sc_tot_mva", 0.0, "SC_tot"),
        ("s_machine_mva", math.nan, "S_i"),
        ("s_machine_mva", 0.0, "S_i"),
        ("sc_tot_mva", math.nan, "SC_tot"),
    ],
)
def test_a_zero_or_nan_rating_or_fault_level_refuses_by_name(field, value, name):
    rows = ROWS.copy()
    rows.loc[0, field] = value
    with pytest.raises(ContractError, match=name):
        su.band_limits(rows, {"G1": [12.5]}, 1.0, clearance_assumed=False)


def test_assumed_inputs_are_listed():
    assert su.band_limits(ROWS, {"G2": [18.0]}, 1.0, clearance_assumed=True)[0][
        "assumed"
    ] == ["eps", "clearance"]
    assert su.band_limits(
        ROWS,
        {"G2": [18.0]},
        1.0,
        clearance_assumed=False,
        eps_pu=0.02,
        eps_assumed=True,
    )[0]["assumed"] == ["eps"]
    one = su.band_limits(
        ROWS, {"G2": [18.0]}, 1.0, clearance_assumed=False, eps_pu=0.02
    )[0]
    assert (one["assumed"], one["eps_pu"], one["limit_mw"]) == (
        [],
        0.02,
        pytest.approx(6.4, rel=1e-12),
    )


@pytest.mark.parametrize(
    "f_comp,emt", [(13.4999, True), (13.5, False), (11.5001, True), (11.5, False)]
)
def test_a_series_resonance_within_the_clearance_marks_the_band_emt_at_the_exact_boundary(
    f_comp, emt
):
    res = pd.DataFrame(
        [
            {
                "case": "max",
                "kind": su.SERIES_KIND,
                "f_comp_hz": f_comp,
                "verdict": "flag",
            },
            {
                "case": "max",
                "kind": "SSCI",
                "f_comp_hz": 12.5,
                "verdict": "not evaluated",
            },
        ]
    )
    band = su.band_limits(
        ROWS, {"G1": [12.5]}, 1.0, clearance_assumed=False, resonance=res
    )[0]
    assert band["emt"] is emt
    assert (su.EMT_NEEDED in band["note"]) is emt


def test_pulsation_from_profile():
    assert su.pulsation_from_profile(None) == (None, [])
    v, cited = su.pulsation_from_profile(
        {su.PULSATION_KEY: {"value": 0.02, "clause": "x", "source": "code"}}
    )
    assert (v, cited[0]["source"]) == (0.02, "code")
    with pytest.raises(ContractError, match=su.PULSATION_KEY):
        su.pulsation_from_profile({su.PULSATION_KEY: {"value": 0.0}})


# --- the campus stage carries the bands (``campus_study.ssti_screens_campus``) -----------------------------------


def test_the_campus_screens_carry_one_band_per_mode_with_the_screens_limit_and_emt_flag(
    tmp_path, monkeypatch
):
    from tests.gridspine.test_campus import t
    from tests.gridspine.test_campus_series_capacitors import cap_spec
    from tests.gridspine.test_campus_torsional_modes import XC, _modes, _screens

    # complement f0 - f_er = 9.055 Hz (max) and 10.428 Hz (min): 9.5 Hz lies within the 1 Hz clearance, 30 Hz not
    out, _ = _screens(
        tmp_path, monkeypatch, _modes(cap_spec(xc_ohm=t(XC)), [t(9.5), t(30.0)])
    )
    bands = {b["mode_hz"]: b for b in out.bands}
    assert set(bands) == {9.5, 30.0}
    assert (bands[9.5]["emt"], bands[30.0]["emt"]) == (True, False)
    assert (
        bands[30.0]["assumed"] == ["eps", "clearance"]
        and bands[30.0]["eps_pu"] == su.DEFAULT_PULSATION_PU
    )
    rows = pd.read_csv(tmp_path / "campus_ssti_uif.csv")
    rows = rows[
        rows["role"].isin(su.BAND_ROLES)
        & (rows["verdict"] != "not evaluated")
        & (rows["uif"] > 0)
    ]
    expected = min(0.01 * r.s_plant_mva / r.uif for r in rows.itertuples())
    assert bands[30.0]["limit_mw"] == pytest.approx(expected, rel=1e-12)


def test_a_campus_without_modes_has_no_bands(tmp_path, monkeypatch):
    from tests.gridspine.test_campus_series_capacitors import cap_spec
    from tests.gridspine.test_campus_torsional_modes import _screens

    out, _ = _screens(tmp_path, monkeypatch, cap_spec())
    assert out.bands == []


@pytest.mark.parametrize(
    "kw,name",
    [
        ({"clearance_hz": 0.0}, "clearance_hz"),
        ({"clearance_hz": -1.0}, "clearance_hz"),
        ({"eps_pu": 0.0}, "eps_pu"),
        ({"eps_pu": -0.01}, "eps_pu"),
    ],
)
def test_a_zero_or_negative_clearance_or_eps_refuses_by_name(kw, name):
    args = {"clearance_hz": 1.0, **kw}
    c = args.pop("clearance_hz")
    with pytest.raises(ContractError, match=name):
        su.band_limits(ROWS, {"G2": [18.0]}, c, clearance_assumed=False, **args)


def test_an_empty_resonance_frame_flags_nothing():
    empty = pd.DataFrame(columns=["case", "kind", "f_comp_hz", "verdict"])
    assert (
        su.band_limits(
            ROWS, {"G1": [12.5]}, 1.0, clearance_assumed=False, resonance=empty
        )[0]["emt"]
        is False
    )


# --- GK A (64) T8, G1 ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "row,unread",
    [
        ({"f_er_hz": 37.5, "f_comp_hz": math.nan, "verdict": "pass"}, True),
        ({"f_er_hz": math.nan, "f_comp_hz": math.nan, "verdict": "flag"}, True),
        # "pass" is no verdict of the engine's and the row has no note: not a row it writes for "no resonance"
        ({"f_er_hz": math.nan, "f_comp_hz": math.nan, "verdict": "pass"}, True),
        (
            {
                "f_er_hz": math.nan,
                "f_comp_hz": math.nan,
                "margin_hz": math.nan,
                "verdict": "clear",
                "note": "clear in the 5-55 Hz scan band",
            },
            False,
        ),
        ({"f_er_hz": 37.5, "f_comp_hz": 30.0, "verdict": "pass"}, False),
    ],
)
def test_a_crossing_series_row_with_no_complement_reads_resonance_unread(row, unread):
    res = pd.DataFrame([{"case": "max", "kind": su.SERIES_KIND, **row}])
    band = su.band_limits(
        ROWS, {"G1": [12.5]}, 1.0, clearance_assumed=False, resonance=res
    )[0]
    assert band["resonance_unread"] is unread and band["emt"] is False
    assert (su.RESONANCE_UNREAD in band["note"]) is unread


def test_an_emt_band_is_not_also_resonance_unread():
    res = pd.DataFrame(
        [
            {
                "case": "max",
                "kind": su.SERIES_KIND,
                "f_comp_hz": 12.5,
                "verdict": "flag",
            },
            {
                "case": "max",
                "kind": su.SERIES_KIND,
                "f_comp_hz": math.nan,
                "verdict": "flag",
            },
        ]
    )
    band = su.band_limits(
        ROWS, {"G1": [12.5]}, 1.0, clearance_assumed=False, resonance=res
    )[0]
    assert band["emt"] is True and band["resonance_unread"] is False
    assert su.EMT_NEEDED in band["note"] and su.RESONANCE_UNREAD not in band["note"]


@pytest.mark.parametrize(
    "clearance,c_source,e_source,assumed",
    [
        (None, "code", "code", ["clearance"]),  # no clearance: the default, assumed
        (0.8, "code", "code", []),
        (0.8, "other", "code", ["clearance"]),
        (0.8, "code", "other", ["eps"]),
        (0.8, "code", None, ["eps"]),  # no eps in the profile: the default, assumed
    ],
)
def test_the_campus_bands_mark_an_input_assumed_unless_the_code_cites_it(
    clearance, c_source, e_source, assumed
):
    from gridspine.drivers import campus_study as cs

    code = (
        None
        if e_source is None
        else {su.PULSATION_KEY: {"value": 0.02, "clause": "x", "source": e_source}}
    )
    c_cited = [{"source": c_source}]
    bands = cs._bands(su, ROWS, {"G1": [12.5]}, clearance, c_cited, code, None)
    assert bands[0]["assumed"] == assumed
    assert bands[0]["eps_pu"] == (su.DEFAULT_PULSATION_PU if e_source is None else 0.02)


# --- a series row with no complement is read only when it says there is no resonance (issue 77 item 1) -----------

CLEAR_ROW = {
    "case": "max",
    "kind": su.SERIES_KIND,
    "f_er_hz": math.nan,
    "f_comp_hz": math.nan,
    "margin_hz": math.nan,
    "verdict": "clear",
    "note": "clear in the 5-55 Hz scan band: series capacitor(s) ['c1'] scanned, no series resonance",
}
NO_CAP_ROW = {
    **CLEAR_ROW,
    "verdict": "not evaluated",
    "note": f"a case note; {ss.NO_SERIES_CAP}; {ss.NO_MACHINES}",
}
CHECK_ROW = {
    **CLEAR_ROW,
    "verdict": "check",
    "note": f"{ss.out_of_band_note({'G1': [3.0]}, 60.0)}; no series resonance in the 5-55 Hz scan band",
}


def _band(*rows):
    return su.band_limits(
        ROWS,
        {"G1": [12.5]},
        1.0,
        clearance_assumed=False,
        resonance=pd.DataFrame(list(rows)),
    )[0]


@pytest.mark.parametrize("row", [CLEAR_ROW, NO_CAP_ROW, CHECK_ROW])
def test_a_row_the_engine_writes_for_no_resonance_leaves_the_band_judged(row):
    band = _band(row)
    assert band["resonance_unread"] is False and band["note"] == ""


@pytest.mark.parametrize(
    "row",
    [
        {**CLEAR_ROW, "verdict": None},
        {**CLEAR_ROW, "verdict": " "},
        {**CLEAR_ROW, "verdict": "ok"},
        {**CLEAR_ROW, "verdict": "flag"},
        {**CLEAR_ROW, "note": None},
        {**CLEAR_ROW, "note": "  "},
        {**CLEAR_ROW, "note": 7},
        {**CLEAR_ROW, "margin_hz": 3.0},
        {**CLEAR_ROW, "f_er_hz": 37.5},
        {**CLEAR_ROW, "f_er_hz": "n/a"},
        {**CLEAR_ROW, "f_er_hz": math.inf},
        {**NO_CAP_ROW, "note": "not evaluated: the case has no fault level"},
        {**NO_CAP_ROW, "note": f"see {ss.NO_SERIES_CAP}"},
        {**NO_CAP_ROW, "margin_hz": 3.0},
        {**NO_CAP_ROW, "verdict": "ok"},
        {**CHECK_ROW, "note": ""},
        {**CHECK_ROW, "note": "missing data"},
        {**CHECK_ROW, "verdict": "ok"},
        {**CHECK_ROW, "f_er_hz": 37.5},
    ],
)
def test_any_other_row_without_a_complement_reads_resonance_unread(row):
    for rows in ([row], [CLEAR_ROW, row], [row, NO_CAP_ROW]):
        band = _band(*rows)
        assert band["resonance_unread"] is True and band["emt"] is False
        assert band["note"] == su.RESONANCE_UNREAD


@pytest.mark.parametrize("gone", ["verdict", "note", "margin_hz", "f_er_hz"])
def test_a_table_without_a_column_the_rule_reads_is_resonance_unread(gone):
    band = _band({k: v for k, v in CLEAR_ROW.items() if k != gone})
    assert band["resonance_unread"] is True


def test_the_campus_screens_judge_a_band_without_a_resonance_and_say_what_was_not_scanned(
    tmp_path, monkeypatch
):
    """
    End to end: a capacitor with no crossing, and no capacitor at all. The bands stay judged on their power;
    without a capacitor the series verdict stays ``not evaluated``, never ``clear``.
    """
    from tests.gridspine.test_campus import campus_spec, t
    from tests.gridspine.test_campus_series_capacitors import cap_spec
    from tests.gridspine.test_campus_torsional_modes import _modes, _screens

    for name, spec, verdict in (
        ("tiny", cap_spec(xc_ohm=t(1e-4)), "clear"),
        ("none", campus_spec(), "not evaluated"),
    ):
        run = tmp_path / name
        run.mkdir()
        out, _ = _screens(run, monkeypatch, _modes(spec, [t(30.0)]))
        series = out.subsync.resonance.query("kind == @ss.SERIES")
        assert series["f_er_hz"].isna().all() and set(series["verdict"]) >= {verdict}
        assert out.subsync_verdict == verdict
        assert [b["resonance_unread"] for b in out.bands] == [False]
        assert su.RESONANCE_UNREAD not in out.bands[0]["note"]
