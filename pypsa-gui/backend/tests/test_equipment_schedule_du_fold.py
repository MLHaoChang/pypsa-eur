# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC 14 S3: the equipment schedule folds the deployment units' identical
transformer and feeder rows (GK A (54) conditions 3 and 4)."""

from __future__ import annotations

import pandas as pd

from services import equipment_schedule as es
from services.dc_layout import LAYOUT_USED_FILE
from tests.test_equipment_schedule import _run, cs


def _t(asset, worst, governing="g", flag=None, capex=100.0, rating=4.0, location="L"):
    return es._worst(
        worst,
        kind="transformer",
        asset=asset,
        location=location,
        rating=rating,
        unit="MVA",
        quantity=1,
        governing=governing,
        source="computed",
        flag=flag,
        library_id="lib1",
        capex_eur=capex,
    )


def _cable(asset, worst):
    return es._worst(
        worst,
        kind="cable",
        asset=asset,
        location="MV - X, 0.3 km",
        rating=240.0,
        unit="mm² Cu",
        quantity=1,
        governing=f"u {worst}",
        source="computed",
        library_id="c1",
        capex_eur=10.0,
    )


def _blank(**kw):
    return {**dict.fromkeys(es.COLUMNS), **kw}


def test_identical_units_fold_to_one_row_whole_dict():
    rows = [
        _t("DU02_CMP1_T", 3.0, "g21", flag="declared_below_chosen"),
        _t("DU01_CMP1_T", 3.5, "g11"),
        _t("DU01_CMP2_T", 3.9, "g12"),
        _t("DU02_CMP2_T", 3.1, "g22"),
        _cable("DU01_FDR", 0.4),
        _cable("DU02_FDR", 0.6),
    ]
    assert es._fold(rows) == [
        {
            **_blank(
                kind="transformer",
                asset="DU01–DU02 compute transformers · 2 per unit",
                location="Each unit: L",
                rating=4.0,
                unit="MVA",
                quantity=4,
                governing="g12",
                source="computed",
                flag="declared_below_chosen",
                library_id="lib1",
                capex_eur=400.0,
            ),
            "_worst": 3.9,
            "members": ["DU01_CMP1_T", "DU01_CMP2_T", "DU02_CMP1_T", "DU02_CMP2_T"],
        },
        {
            **_blank(
                kind="cable",
                asset="DU01–DU02 feeders",
                location="Each unit: MV - X, 0.3 km",
                rating=240.0,
                unit="mm² Cu",
                quantity=2,
                governing="u 0.6",
                source="computed",
                library_id="c1",
                capex_eur=20.0,
            ),
            "_worst": 0.6,
            "members": ["DU01_FDR", "DU02_FDR"],
        },
    ]


def test_a_member_that_differs_stays_its_own_row():
    odd = _t("DU03_CMP1_T", 5.0, rating=6.3)
    rows = [_t("DU01_CMP1_T", 3.0), odd, _t("DU02_CMP1_T", 3.0), _t("DU04_CMP1_T", 3.0)]
    out = es._fold(rows)
    assert [r["asset"] for r in out] == [
        "DU01, DU02, DU04 compute transformers · 1 per unit",
        "DU03_CMP1_T",
    ]
    assert out[1] is odd


def test_every_members_flags_fold_once_in_name_order():
    rows = [
        _t("DU02_MEC1_T", 1.0, flag="b; a"),
        _t("DU01_MEC1_T", 1.0, flag="a"),
        _t("DU03_MEC1_T", 1.0),
    ]
    assert es._fold(rows)[0]["flag"] == "a; b"
    assert es._fold([_t("DU01_MEC1_T", 1.0), _t("DU02_MEC1_T", 1.0)])[0]["flag"] is None


def test_two_members_with_different_flags_lose_neither():
    out = es._fold([_t("DU01_CMP1_T", 1.0, flag="x"), _t("DU02_CMP1_T", 1.0, flag="y")])
    assert len(out) == 1 and out[0]["flag"] == "x; y"


def test_an_uneven_group_says_how_many_in_all_and_the_buses_read_with_a_dot():
    rows = [
        _t("DU01_CMP1_T", 1.0, location="DU01_MV / DU01_CMP1"),
        _t("DU01_CMP2_T", 1.0),
        _t("DU02_CMP1_T", 1.0),
    ]
    out = es._fold(rows)[0]
    assert out["asset"] == "DU01–DU02 compute transformers · 3 in all"
    assert out["location"] == "Each unit: DU01_MV · DU01_CMP1"


def test_a_member_from_another_source_stays_its_own_row():
    other = {**_t("DU02_CHL1_T", 1.0), "source": "declared"}
    out = es._fold([_t("DU01_CHL1_T", 1.0), other, _t("DU03_CHL1_T", 1.0)])
    assert [r["asset"] for r in out] == [
        "DU01, DU03 chillers transformers · 1 per unit",
        "DU02_CHL1_T",
    ]


def test_an_unknown_capex_or_quantity_is_unknown_in_the_fold():
    out = es._fold([_t("DU01_SUP1_T", 1.0, capex=None), _t("DU02_SUP1_T", 1.0)])
    assert out[0]["capex_eur"] is None and out[0]["quantity"] == 2
    assert out[0]["asset"] == "DU01–DU02 support transformers · 1 per unit"


def test_core_and_hand_named_rows_are_never_folded():
    rows = [
        _t("CORE_SUP1_T", 1.0),
        _t("CORE_SUP2_T", 1.0),
        _t("TR1", 1.0),
        _t("TR2", 1.0),
        _t("DU1_CMP1_T", 1.0),
        _t("DU01_XYZ1_T", 1.0),
        _t("du01_CMP1_T", 1.0),
        # GK A (54) A2: anchored at both ends, two digits, the exact suffixes.
        _t("DU01_CMP1_TX", 1.0),
        _t("DU02_CMP1_TX", 1.0),
        _cable("DU01_FDR2", 0.1),
        _cable("DU02_FDR2", 0.1),
        _t("DU001_CMP1_T", 1.0),
        _t("DU002_CMP1_T", 1.0),
    ]
    assert es._fold(rows) == rows


def test_flags_join_in_member_name_order_not_alphabetical():
    rows = [_t("DU02_CMP1_T", 1.0, flag="a"), _t("DU01_CMP1_T", 1.0, flag="z; m")]
    assert es._fold(rows)[0]["flag"] == "z; m; a"


def test_an_unmeasured_member_never_folds_into_measured_ones():
    # GK A (54) A4: the measured worst governs the measured rows only; the
    # members with no measure fold among themselves, never under it.
    rows = [
        _t("DU01_CMP1_T", 3.0, "g1"),
        _t("DU02_CMP1_T", None, "n2"),
        _t("DU03_CMP1_T", 3.5, "g3"),
        _t("DU04_CMP1_T", None, "n4"),
    ]
    out = es._fold(rows)
    assert [(r["members"], r["governing"]) for r in out] == [
        (["DU01_CMP1_T", "DU03_CMP1_T"], "g3"),
        (["DU02_CMP1_T", "DU04_CMP1_T"], "n2"),
    ]


def _du_sizing(run):
    base = {
        "units": 1,
        "unit_rating_mva": 4.0,
        "max_s_intact_mva": 3.0,
        "max_s_n1_mva": 0.0,
        "required_unit_mva": 3.6,
        "recommended_unit_mva": 4.0,
        "margin": 0.2,
        "n_minus_1": False,
        "worst_period": 2030,
        "worst_hour": 5,
    }
    pd.DataFrame(
        [
            {**base, "group": g, "required_unit_mva": 3.0 + i / 10}
            for i, g in enumerate(["DU01_CMP1_T", "DU02_CMP1_T"])
        ]
    ).to_csv(run / cs.SIZING_TRAFO_CSV, index=False)


def test_build_folds_only_a_layout_run_and_expand_gives_the_units(tmp_path):
    run = _run(tmp_path)
    _du_sizing(run)
    plain = es.build(run)
    assert [r["asset"] for r in plain["rows"] if r["kind"] == "transformer"] == [
        "DU01_CMP1_T",
        "DU02_CMP1_T",
    ]
    assert all("_worst" not in r and "members" not in r for r in plain["rows"])
    (run / LAYOUT_USED_FILE).write_text('{"sha256": "x"}')
    assert es.build(run, expand=True) == plain
    folded = es.build(run)
    tr = [r for r in folded["rows"] if r["kind"] == "transformer"]
    assert [(r["asset"], r["quantity"], r["members"]) for r in tr] == [
        (
            "DU01–DU02 compute transformers · 1 per unit",
            2,
            ["DU01_CMP1_T", "DU02_CMP1_T"],
        )
    ]
    assert (
        tr[0]["governing"] == plain["rows"][1]["governing"]
    )  # the worst (3.1 MVA) member
    assert "_worst" not in tr[0]
    rest = [r for r in folded["rows"] if r["kind"] != "transformer"]
    assert rest == [r for r in plain["rows"] if r["kind"] != "transformer"]
    # The workbook takes the folded rows, in the schedule's columns only.
    sheet = pd.read_excel(
        __import__("io").BytesIO(es.to_xlsx(folded)), sheet_name="Schedule"
    )
    assert list(sheet.columns) == [es._HEAD[c] for c in es.COLUMNS]
    assert sheet["Asset"].tolist()[0] == "DU01–DU02 compute transformers · 1 per unit"


def test_one_unit_reads_as_itself_not_a_span():
    out = es._fold([_t("DU01_CMP1_T", 1.0), _t("DU01_CMP2_T", 1.0)])
    assert out[0]["asset"] == "DU01 compute transformers · 2 per unit"


def test_a_row_without_an_asset_name_is_left_alone():
    rows = [_t(None, 1.0), _t("DU01_CMP1_T", 1.0)]
    assert es._fold(rows) == rows
