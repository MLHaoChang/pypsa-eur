"""Campus electrical equipment takes a default write-off (CAMPUS-DEPR-1 Germany, CAMPUS-DEPR-2 USA).

Lives from the AfA table for energy and water supply, by analogy: 20 years for transformers,
switchgear, capacitor banks and STATCOMs, 35 for a cable above 1 kV, 25 below. A shunt reactor has
no line and stays unset. Under the US pack everything takes IRS class 00.4, 15 years. Canada and the
Netherlands have no default.
"""

from __future__ import annotations

from datetime import date

import pytest

from models.finance import FinanceInputs
from services.finance.case import ExtraAssetPart, ExtraOwnerAsset
from services.finance.engine import run_case
from services.finance.packs.base import load_pack
from services.finance.tax_layers import OwnerAsset, resolve_tax_layers, write_off_notes
from tests.test_finance_staged import _case

COD = date(2028, 1, 1)
DE = load_pack("eu_de", as_of=date(2026, 6, 1))


def _resolve(
    kind,
    voltage=None,
    *,
    only_plant=False,
    acquired=date(2028, 1, 1),
    typed=None,
    pack=DE,
    **kw,
):
    name = "campus:X_1#1"
    fin = FinanceInputs(
        financial_close=COD,
        tax_losses="offset_other_income",
        acquisition_date=acquired,
        depreciation_class_by_asset={name: typed} if typed else {},
        **kw,
    )
    asset = OwnerAsset(
        name, "", 1000.0, campus_kind=kind, voltage_kv=voltage, only_plant=only_plant
    )
    return resolve_tax_layers(pack, fin, [asset], COD)


@pytest.mark.parametrize(
    "kind, voltage, years",
    [
        ("transformer", None, 20),
        ("switchgear", None, 20),
        ("capacitor_bank", None, 20),
        ("statcom", None, 20),
        ("cable", 33.0, 35),
        ("cable", 1.0, 25),
        ("cable", 0.4, 25),
    ],
)
def test_each_kind_takes_its_line_of_the_table(kind, voltage, years):
    res = _resolve(kind, voltage, hebesatz_pct=400.0)
    assert res.missing == []
    assert [layer.depreciation[0].name for layer in res.layers] == [
        f"campus:X_1#1:afa_{years}"
    ] * 2
    assert any(
        f.startswith("depreciation_class_assumed:campus:X_1#1:") for f in res.flags
    )
    assert "BStBl. I 1995 S. 144" in res.sources["afa_campus_useful_life_years"]


@pytest.mark.parametrize(
    "kind, voltage, only_plant, why",
    [
        ("shunt_reactor", None, False, "the German table has no line for it"),
        (
            "cable",
            None,
            False,
            "its voltage is not known: enter it in the asset library, or set the class",
        ),
        (
            "cable",
            33.0,
            True,
            "it serves only a plant, so it follows that plant's life and not the table",
        ),
        (
            "transformer",
            None,
            True,
            "it serves only a plant, so it follows that plant's life and not the table",
        ),
    ],
)
def test_equipment_without_a_default_is_named_with_the_reason(
    kind, voltage, only_plant, why
):
    res = _resolve(kind, voltage, only_plant=only_plant, hebesatz_pct=400.0)
    assert res.layers == () and f"depreciation_class:campus:X_1#1: {why}" in res.missing


def test_a_typed_class_wins_and_is_not_called_assumed():
    res = _resolve("transformer", typed="afa_30", hebesatz_pct=400.0)
    assert res.layers[0].depreciation[0].name == "campus:X_1#1:afa_30"
    assert not [f for f in res.flags if "assumed" in f]


def test_the_default_follows_the_german_window():
    res = _resolve("transformer", acquired=date(2027, 12, 31), hebesatz_pct=400.0)
    assert res.layers[0].depreciation[0].name == "campus:X_1#1:db_0.15_20"


@pytest.mark.parametrize(
    "pack, kw",
    [
        ("ca_federal", {"state_rate": 0.0}),
        ("eu_nl", {}),
    ],
)
def test_the_other_countries_have_no_default(pack, kw):
    res = _resolve("transformer", pack=load_pack(pack, as_of=date(2026, 6, 1)), **kw)
    assert "depreciation_class:campus:X_1#1" in res.missing


US = load_pack("us_federal", as_of=date(2026, 6, 1))


@pytest.mark.parametrize(
    "kind, voltage", [("transformer", None), ("shunt_reactor", None), ("cable", None)]
)
def test_the_us_default_is_one_assumed_class_for_every_kind(kind, voltage):
    res = _resolve(kind, voltage, pack=US, state_rate=0.0)
    assert res.missing == []
    assert res.layers[0].depreciation[0].name == "campus:X_1#1:macrs_15"
    assert res.flags.count("depreciation_class_assumed:campus:X_1#1:macrs_15") == 1
    assert "asset class 00.4" in res.sources["macrs_campus_class"]
    (said,) = write_off_notes(res.flags)
    assert said.startswith("The tax write-off of “campus:X_1#1” (15 years) is assumed")
    assert "above 500 kW" in said and "German" not in said


def test_the_us_default_leaves_a_typed_class_and_equipment_of_one_plant_alone():
    typed = _resolve("transformer", pack=US, typed="macrs_7", state_rate=0.0)
    assert typed.layers[0].depreciation[0].name == "campus:X_1#1:macrs_7"
    assert not [f for f in typed.flags if "assumed" in f]
    plant = _resolve("cable", only_plant=True, pack=US, state_rate=0.0)
    assert plant.missing == [
        "depreciation_class:campus:X_1#1: it serves only a plant, so it follows that plant's class"
    ]


def test_a_us_asset_that_is_no_campus_equipment_still_needs_a_class():
    fin = FinanceInputs(financial_close=COD, acquisition_date=COD, state_rate=0.0)
    res = resolve_tax_layers(US, fin, [OwnerAsset("pv", "solar", 1000.0)], COD)
    assert "depreciation_class:pv" in res.missing


def test_a_case_with_campus_equipment_establishes_its_tax():
    """`pv` typed; the cable (35 years) and its case: 1 100 + 220 depreciated from 2031."""
    cable = ExtraOwnerAsset(
        name="campus:CB#1",
        kind="cable",
        basis="per_km",
        quantity=2.0,
        parts=(ExtraAssetPart("investment", 100.0, 40.0, 0.0),),
        build_year=2031,
        source="campus_study",
        source_hash="0" * 16,
        voltage_kv=33.0,
    )
    import dataclasses

    case = _case(
        fin_over={
            "tax_pack_id": "eu_de",
            "hebesatz_pct": 400.0,
            "acquisition_date": date(2031, 1, 1),
            "depreciation_class_by_asset": {"pv": "afa_20", "bess": "afa_10"},
        }
    )
    case = dataclasses.replace(
        case, assets=(*case.assets, cable.asset_finance()), extra_assets=(cable,)
    )
    r = run_case(case, DE)
    assert not r.reasons.get("tax"), r.reasons
    first = dict(zip(r.tl.years.tolist(), r.tax.depreciation["kst"], strict=True))[2031]
    assert first == pytest.approx(
        (1100.0 / 20 + 220.0 / 35) / 1.02
    )  # paid a year before (E5-24)
    words = write_off_notes(r.flags)
    assert words == [
        "The tax write-off of “campus:CB#1” (35 years) is assumed from the German table for public energy supply, "
        "by analogy: set its depreciation class to replace it. Equipment that serves only one plant "
        "follows that plant's life instead."
    ]


def test_the_case_hands_each_cables_voltage_and_use_to_the_tax():
    import dataclasses

    def cable(name, voltage, only_plant):
        return ExtraOwnerAsset(
            name=name,
            kind="cable",
            basis="per_km",
            quantity=1.0,
            parts=(ExtraAssetPart("investment", 100.0, 40.0, 0.0),),
            build_year=2031,
            source="campus_study",
            source_hash="0" * 16,
            voltage_kv=voltage,
            only_plant=only_plant,
        )

    def run(*cables):
        case = _case(
            fin_over={
                "tax_pack_id": "eu_de",
                "hebesatz_pct": 400.0,
                "acquisition_date": date(2031, 1, 1),
                "depreciation_class_by_asset": {"pv": "afa_20", "bess": "afa_10"},
            }
        )
        assets = (*case.assets, *(c.asset_finance() for c in cables))
        return run_case(
            dataclasses.replace(case, assets=assets, extra_assets=cables), DE
        )

    low = run(cable("campus:LV#1", 0.4, False))
    assert "depreciation_class_assumed:campus:LV#1:25" in low.flags
    plant = run(cable("campus:LV#1", 0.4, False), cable("campus:PV#1", 33.0, True))
    (why,) = plant.reasons["tax"]
    assert why.startswith("tax_input_missing:depreciation_class:campus:PV#1: it serves")


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), "33", True])
def test_a_voltage_that_is_none_is_refused(bad):
    with pytest.raises(ValueError, match="voltage_kv"):
        ExtraOwnerAsset(
            name="c",
            kind="cable",
            basis="per_km",
            quantity=1.0,
            parts=(ExtraAssetPart("investment", 1.0, 40.0, 0.0),),
            build_year=2031,
            source="campus_study",
            source_hash="0" * 16,
            voltage_kv=bad,
        )


def test_one_sentence_says_every_assumed_write_off():
    flags = [f"depreciation_class_assumed:campus:tr#{i}:20" for i in range(1, 8)]
    assert write_off_notes(flags[:1]) == [
        "The tax write-off of “campus:tr#1” (20 years) is assumed from the German table for public "
        "energy supply, by analogy: set its depreciation class to replace it. Equipment that serves "
        "only one plant follows that plant's life instead."
    ]
    (said,) = write_off_notes(flags)
    assert (
        "“campus:tr#5” (20 years) and 2 more is assumed" in said and "tr#6" not in said
    )
    assert "set their depreciation classes" in said
