"""Each purchase takes the tax write-off open in its own year (engine check E5-07).

Hand figures. Germany, §7 Abs. 2 EStG: acquired 2025-07-01 to 2027-12-31, else straight-line.
Canada, Class 43.1 (30 %): the first year takes 100 % in use before 2030, 75 % in 2030-2031,
55 % in 2032-2033, then half the rate (15 %). USA: 100 % bonus for property acquired after
2025-01-19; before, 20 % in service in 2026.
"""

from __future__ import annotations

import io
from datetime import date

import pytest
from openpyxl import load_workbook

from models.finance import FinanceInputs
from services.finance.engine import run_case
from services.finance.export_xlsx import build_workbook
from services.finance.investment_case_runner import assumptions_digest
from services.finance.packs.base import load_pack
from services.finance.report import assemble_finance_sections
from services.finance.tax_layers import OwnerAsset, resolve_tax_layers, write_off_words
from tests.test_finance_staged import _case

PACK = {
    j: load_pack(j, as_of=date(2026, 6, 1))
    for j in ("eu_de", "ca_federal", "us_federal")
}
BESS = OwnerAsset("bess", "battery", 1000.0)


def _resolve(pack, cls, years, *, cod, acquired, staged=(), asset=BESS, **kw):
    fin = FinanceInputs(
        financial_close=cod,
        tax_losses="offset_other_income",
        acquisition_date=acquired,
        depreciation_class_by_asset={asset.name: cls} if cls else {},
        **kw,
    )
    return resolve_tax_layers(
        PACK[pack],
        fin,
        [asset],
        cod,
        purchases={asset.name: tuple(years)},
        staged=staged,
    )


def _later(layer):
    return {year: c for _, year, c in layer.later}


def test_german_declining_balance_ends_with_its_window():
    res = _resolve(
        "eu_de",
        "db_0.15_20",
        (2027, 2028),
        cod=date(2026, 12, 1),
        acquired=date(2026, 12, 1),
        hebesatz_pct=400.0,
    )
    for layer in res.layers:
        assert layer.depreciation[0].name == "bess:db_0.15_20"
        assert {y: c.name for y, c in _later(layer).items()} == {
            2027: "bess:db_0.15_20",
            2028: "bess:afa_20",
        }
        # The COD's month: December of the purchase's year is one twelfth of a year.
        assert _later(layer)[2028].schedule[0] == pytest.approx(1 / 20 / 12)
    assert "depreciation_class_closed:bess:2028:afa_20" in res.flags
    assert not [f for f in res.flags if ":2027:" in f]


@pytest.mark.parametrize(
    "acquired, used",
    [
        (date(2025, 6, 30), "afa_20"),
        (date(2025, 7, 1), "db_0.15_20"),
        (date(2027, 12, 31), "db_0.15_20"),
        (date(2028, 1, 1), "afa_20"),
    ],
)
def test_the_first_build_is_held_to_the_window_too(acquired, used):
    res = _resolve(
        "eu_de",
        "db_0.15_20",
        (),
        cod=date(2028, 1, 1),
        acquired=acquired,
        hebesatz_pct=400.0,
    )
    assert res.layers[0].depreciation[0].name == f"bess:{used}"
    closed = f"depreciation_class_closed:bess:{acquired.year}:afa_20"
    assert (closed in res.flags) == (used == "afa_20")


def test_a_declining_balance_class_needs_the_acquisition_date():
    res = _resolve(
        "eu_de",
        "db_0.15_20",
        (),
        cod=date(2028, 1, 1),
        acquired=None,
        hebesatz_pct=400.0,
    )
    assert "acquisition_date" in res.missing and res.layers == ()


def test_a_german_default_is_worked_out_for_each_purchase():
    res = _resolve(
        "eu_de",
        None,
        (2045,),
        cod=date(2027, 1, 1),
        acquired=date(2026, 10, 1),
        hebesatz_pct=400.0,
        asset=OwnerAsset("pv", "solar", 1000.0),
    )
    kst = res.layers[1]
    assert kst.depreciation[0].name.startswith("pv:db_")
    assert _later(kst)[2045].name == "pv:afa_20"
    assert "depreciation_class_closed:pv:2045:afa_20" in res.flags


def test_the_canadian_first_year_steps_down_by_the_purchases_own_year():
    res = _resolve(
        "ca_federal",
        "cca_43.1",
        (2029, 2030, 2032, 2034),
        cod=date(2028, 1, 1),
        acquired=date(2026, 6, 1),
        state_rate=0.115,
    )
    assert [layer.name for layer in res.layers] == ["federal", "provincial"]
    for layer in res.layers:
        assert {y: c.schedule[0] for y, c in _later(layer).items()} == pytest.approx(
            {2029: 1.0, 2030: 0.75, 2032: 0.55, 2034: 0.15}
        )
    assert [f for f in res.flags if f.startswith("first_year")] == [
        "first_year_allowance_closed:bess:2034"
    ]


def test_a_closed_canadian_class_gives_way_to_class_43_1():
    res = _resolve(
        "ca_federal",
        "cca_43.2",
        (2036,),
        cod=date(2026, 1, 1),
        acquired=date(2024, 6, 1),
        state_rate=0.0,
    )
    assert res.layers[0].depreciation[0].name == "bess:cca_43.2"
    assert _later(res.layers[0])[2036].name == "bess:cca_43.1"
    assert "depreciation_class_closed:bess:2036:cca_43.1" in res.flags


def test_the_us_bonus_follows_the_purchases_own_date_and_never_reaches_the_state():
    res = _resolve(
        "us_federal",
        "macrs_5",
        (2036,),
        cod=date(2026, 1, 1),
        acquired=date(2025, 1, 1),
        state_rate=0.05,
        small_business_163j=True,
    )
    state, federal = res.layers
    assert (
        federal.depreciation[0].bonus,
        _later(federal)[2036].bonus,
    ) == pytest.approx((0.2, 1.0))
    assert (state.depreciation[0].bonus, _later(state)[2036].bonus) == (0.0, 0.0)


@pytest.mark.parametrize(
    "pack, cls, kw",
    [
        ("eu_de", "afa_20", {"hebesatz_pct": 400.0}),
        ("us_federal", "sl_10", {"state_rate": 0.05}),
    ],
)
def test_a_straight_line_class_is_the_same_in_every_year(pack, cls, kw):
    res = _resolve(
        pack, cls, (2033, 2041), cod=date(2026, 7, 1), acquired=date(2026, 7, 1), **kw
    )
    for layer in res.layers:
        assert {c.schedule for c in _later(layer).values()} == {
            layer.depreciation[0].schedule
        }
    assert not [f for f in res.flags if "closed" in f]


CANADA = {
    "tax_pack_id": "ca_federal",
    "state_rate": 0.0,
    "financial_close": date(2026, 6, 1),
    "acquisition_date": date(2026, 6, 1),
    "depreciation_class_by_asset": {"pv": "cca_43.1", "bess": "cca_43.1"},
}


def test_a_case_writes_a_stage_and_a_replacement_off_from_their_own_years():
    """`pv` in use 2031 (75 %), `bess` a stage in 2035 and its part in 2037 (15 %), no replacement
    before. Escalation 2 % from the base year, contingency 10 %."""
    case = _case(
        fin_over={
            **CANADA,
            "financial_close": date(2030, 1, 1),
            "replacement_capex": [(2037, "bess", 100.0)],
        }
    )
    r = run_case(case, PACK["ca_federal"])
    assert not r.reasons.get("tax"), r.reasons
    dep = dict(zip(r.tl.years.tolist(), r.tax.depreciation["federal"], strict=True))
    pv, stage, part = 1100.0, 550.0 * 1.02**3, 100.0 * 1.02**6
    assert dep[2031] == pytest.approx(0.75 * pv)
    assert dep[2035] == pytest.approx(0.25 * 0.3 * 0.7**3 * pv + 0.15 * stage)
    assert dep[2037] == pytest.approx(
        0.25 * 0.3 * 0.7**5 * pv + 0.85 * 0.3 * 0.7 * stage + 0.15 * part
    )
    assert sum(dep.values()) == pytest.approx(pv + stage + part)


def test_a_stage_may_take_the_us_bonus_of_its_own_year():
    case = _case(
        fin_over={
            "tax_pack_id": "us_federal",
            "state_rate": 0.0,
            "small_business_163j": True,
            "acquisition_date": date(2025, 1, 1),
            "depreciation_class_by_asset": {"pv": "sl_10", "bess": "macrs_5"},
        }
    )
    r = run_case(case, PACK["us_federal"])
    dep = dict(zip(r.tl.years.tolist(), r.tax.depreciation["federal"], strict=True))
    assert dep[2035] == pytest.approx(
        110.0 + 550.0 * 1.02**3
    )  # pv's tenth, the stage in full


def test_the_case_workbook_says_which_write_off_is_closed():
    case = _case(
        fin_over={
            "tax_pack_id": "eu_de",
            "hebesatz_pct": 400.0,
            "acquisition_date": date(2027, 1, 1),
            "depreciation_class_by_asset": {"pv": "afa_20", "bess": "db_0.15_20"},
        }
    )
    result = run_case(case, PACK["eu_de"])
    book = load_workbook(
        io.BytesIO(build_workbook(assemble_finance_sections(result, case)))
    )
    caveats = [
        row[1]
        for row in book["Summary"].iter_rows(values_only=True)
        if row[0] == "Caveat"
    ]
    assert (
        "The tax write-off set for bess is closed for what is bought in 2035: "
        "straight-line over 20 years applies."
    ) in caveats
    assert write_off_words("remaining_basis_written_off:kst") is None


def test_a_case_stored_before_the_rule_reads_out_of_date():
    base = dict(finance={"a": 1}, commercial=None, dispatch="d0")
    assert "tax_schedules" in assumptions_digest(**base, packs={"ca_federal": "h"})[1]
    assert "tax_schedules" not in assumptions_digest(**base, packs={})[1]
