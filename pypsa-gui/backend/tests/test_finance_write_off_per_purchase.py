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
from services.finance.investment_case_runner import assumptions_digest, case_rules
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
        (date(2020, 1, 1), "db_0.15_20"),
        (date(2022, 12, 31), "db_0.15_20"),
        (date(2023, 1, 1), "afa_20"),
        (date(2024, 3, 31), "afa_20"),
        (date(2024, 4, 1), "db_0.15_20"),
        (date(2024, 12, 31), "db_0.15_20"),
        (date(2025, 1, 1), "afa_20"),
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
    closed = f"depreciation_class_closed:bess:{acquired}:afa_20"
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


@pytest.mark.parametrize("cls", ["db_0.15_20", None])
def test_before_the_first_window_the_tax_is_not_established(cls):
    pv = OwnerAsset("pv", "solar", 1000.0)
    res = _resolve(
        "eu_de",
        cls,
        (),
        cod=date(2020, 1, 1),
        acquired=date(2019, 12, 31),
        hebesatz_pct=400.0,
        asset=pv,
    )
    assert res.layers == () and not [f for f in res.flags if "closed" in f]
    assert res.missing == [
        "depreciation_class:pv: the tax pack does not hold the declining-balance rule for property bought before 2020-01-01"
    ]


@pytest.mark.parametrize(
    "acquired, solar, wind",
    [  # life 20 and 16 years: the multiple of straight-line, or the cap where it is lower
        (date(2021, 6, 1), "db_0.125_20", "db_0.15625_16"),
        (date(2024, 5, 1), "db_0.1_20", "db_0.125_16"),
        (date(2024, 2, 1), "afa_20", "afa_16"),
        (date(2026, 6, 1), "db_0.15_20", "db_0.1875_16"),
    ],
)
def test_a_german_default_takes_the_rate_of_its_own_window(acquired, solar, wind):
    for carrier, want in (("solar", solar), ("onwind", wind)):
        asset = OwnerAsset("a", carrier, 1000.0)
        res = _resolve(
            "eu_de",
            None,
            (),
            cod=acquired,
            acquired=acquired,
            hebesatz_pct=400.0,
            asset=asset,
        )
        name, _, life = (
            res.layers[0].depreciation[0].name.partition(":")[2].rpartition("_")
        )
        assert (
            name.partition("_")[0] == want.partition("_")[0]
            and life == want.rpartition("_")[2]
        )
        if want.startswith("db_"):
            assert float(name[3:]) == pytest.approx(float(want.split("_")[1]))
            today = PACK["eu_de"].rule("degressive_afa").source
            assert (res.sources["degressive_afa"] == today) == (acquired.year > 2025)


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


def test_a_first_build_in_a_closed_canadian_class_is_refused_and_named():
    res = _resolve(
        "ca_federal",
        "cca_43.2",
        (),
        cod=date(2026, 1, 1),
        acquired=date(2025, 1, 1),
        state_rate=0.0,
    )
    assert res.layers == ()
    assert any(
        m.startswith("depreciation_class:bess:") and "before 2025-01-01" in m
        for m in res.missing
    )


def test_a_pack_without_a_window_keeps_a_declining_balance():
    pack = load_pack("eu_nl", as_of=date(2026, 6, 1))
    fin = FinanceInputs(
        financial_close=date(2026, 1, 1),
        tax_losses="offset_other_income",
        acquisition_date=date(2026, 1, 1),
        depreciation_class_by_asset={"bess": "db_0.15_20"},
    )
    res = resolve_tax_layers(
        pack, fin, [BESS], date(2026, 1, 1), purchases={"bess": (2040,)}
    )
    assert _later(res.layers[0])[2040].name == "bess:db_0.15_20"
    assert not [f for f in res.flags if "closed" in f]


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
    # `pv` is paid in 2030, a year before the case's money year (E5-24).
    pv, stage, part = 1100.0 / 1.02, 550.0 * 1.02**3, 100.0 * 1.02**6
    assert dep[2031] == pytest.approx(0.75 * pv)
    assert dep[2035] == pytest.approx(0.25 * 0.3 * 0.7**3 * pv + 0.15 * stage)
    assert dep[2037] == pytest.approx(
        0.25 * 0.3 * 0.7**5 * pv + 0.85 * 0.3 * 0.7 * stage + 0.15 * part
    )
    assert sum(dep.values()) == pytest.approx(pv + stage + part)


def test_each_replacement_takes_the_allowance_of_its_own_year():
    """`pv` in use 2031 (75 %), its part bought again in 2033 (55 %) and in 2036 (15 %)."""
    case = _case(
        fin_over={
            **CANADA,
            "financial_close": date(2030, 1, 1),
            "replacement_capex": [(2033, "pv", 100.0), (2036, "pv", 100.0)],
        }
    )
    r = run_case(case, PACK["ca_federal"])
    dep = dict(zip(r.tl.years.tolist(), r.tax.depreciation["federal"], strict=True))
    pv, early, late = 1100.0 / 1.02, 100.0 * 1.02**2, 100.0 * 1.02**5
    stage = 550.0 * 1.02**3
    assert dep[2033] == pytest.approx(0.25 * 0.3 * 0.7 * pv + 0.55 * early)
    assert dep[2036] == pytest.approx(
        0.25 * 0.3 * 0.7**4 * pv
        + 0.45 * 0.3 * 0.7**2 * early
        + 0.15 * late
        + 0.85 * 0.3 * stage
    )


@pytest.mark.parametrize(
    "pack, cls, kw",
    [("eu_de", "afa_20", {"hebesatz_pct": 400.0}), ("eu_nl", "db_0.15_20", {})],
)
def test_a_class_without_a_date_needs_no_acquisition_date(pack, cls, kw):
    fin = FinanceInputs(
        financial_close=date(2026, 1, 1),
        tax_losses="offset_other_income",
        depreciation_class_by_asset={"bess": cls},
        **kw,
    )
    res = resolve_tax_layers(
        load_pack(pack, as_of=date(2026, 6, 1)), fin, [BESS], date(2026, 1, 1)
    )
    assert "acquisition_date" not in res.missing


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
        110.0 / 1.02 + 550.0 * 1.02**3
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
        "The tax write-off set for “bess” is not available for purchases in 2035: "
        "straight-line over 20 years is used instead."
    ) in caveats
    assert write_off_words("remaining_basis_written_off:kst") is None


def test_each_asset_has_one_line_with_its_years_together():
    years = (2028, 2029, 2030, 2031, 2032, 2033, 2034)
    res = _resolve(
        "eu_de",
        "db_0.15_20",
        years,
        cod=date(2025, 3, 1),
        acquired=date(2025, 3, 1),
        hebesatz_pct=400.0,
    )
    closed = [f for f in res.flags if f.startswith("depreciation_class_closed")]
    assert [write_off_words(f) for f in closed] == [
        f"The tax write-off set for “bess” is not available for {bought}: "
        "straight-line over 20 years is used instead."
        for bought in (
            "a purchase on 1 March 2025",
            "purchases in 2028, 2029, 2030, 2031, 2032 and 2 more",
        )
    ]
    assert write_off_words("first_year_allowance_closed:a:b:2034,2036") == (
        "The first-year tax allowance is not available for “a:b” in 2034 and 2036: "
        "the ordinary half-year rule is used instead."
    )


@pytest.mark.parametrize(
    "pack, classes, moved",
    [
        ("eu_de", {"bess": "db_0.15_20"}, True),
        ("eu_de", {"bess": "afa_20"}, False),
        ("eu_de", {}, True),  # the default may be a declining balance
        ("ca_federal", {"bess": "cca_43.1"}, True),
        ("us_federal", {"bess": "macrs_5"}, True),
        ("us_federal", {"bess": "sl_10"}, False),
        ("us_federal", {}, False),  # no class: the case has no tax section
        ("eu_nl", {"bess": "slm_20"}, False),
        (None, {"bess": "macrs_5"}, False),
    ],
)
def test_only_a_case_with_a_dated_write_off_reads_out_of_date(pack, classes, moved):
    commercial = {
        "value_flows": {
            "asset_owners": [{"component": "StorageUnit", "asset_id": "bess"}]
        }
    }
    # No price growth of equipment, so E5-24's rule stays out.
    finance = {
        "tax_pack_id": pack,
        "depreciation_class_by_asset": classes,
        "escalation": {"capex": 0.0},
    }
    rules = case_rules(commercial, finance)
    # `lcoe` marks every case with a commercial config (E5-02).
    assert rules == {"lcoe": 2, **({"write_off": 1} if moved else {})}
    base = dict(finance=finance, commercial=commercial, dispatch="d0", packs={})
    assert assumptions_digest(**base)[1].get("case_rules", {}) == rules


def test_a_campus_asset_without_a_class_counts_as_dated_in_germany():
    finance = {
        "tax_pack_id": "eu_de",
        "depreciation_class_by_asset": {"bess": "afa_20"},
        "escalation": {"capex": 0.0},
    }
    base = dict(finance=finance, commercial=None, dispatch="d0", packs={})
    assert assumptions_digest(**base, extra_assets="x")[1]["case_rules"] == {
        "write_off": 1
    }
    assert "case_rules" not in assumptions_digest(**base)[1]


def test_a_later_stage_without_the_first_year_allowance_says_so():
    kw = dict(
        cod=date(2028, 1, 1),
        acquired=date(2026, 6, 1),
        state_rate=0.0,
        staged=("bess",),
    )
    late = _resolve("ca_federal", "cca_43.1", (2035,), **kw)
    assert late.layers[0].depreciation[0].schedule[0] == pytest.approx(0.15)
    assert [write_off_words(f) for f in late.flags if f.startswith("first_year")] == [
        "The first-year tax allowance is not available for “bess” in 2035: "
        "the ordinary half-year rule is used instead."
    ]
    early = _resolve("ca_federal", "cca_43.1", (2031,), **kw)
    assert early.layers[0].depreciation[0].schedule[0] == pytest.approx(0.75)
    # A first build that misses it itself: its replacement loses nothing.
    none = _resolve(
        "ca_federal",
        "cca_43.1",
        (2045,),
        cod=date(2036, 1, 1),
        acquired=date(2036, 1, 1),
        state_rate=0.0,
    )
    for res in (early, none):
        assert not [f for f in res.flags if f.startswith("first_year")]


def test_a_bonus_of_a_later_purchase_alone_is_stated_for_the_state():
    kw = dict(
        cod=date(2028, 1, 1),
        acquired=date(2025, 1, 1),
        state_rate=0.05,
        small_business_163j=True,
    )
    assert (
        "state_bonus_decoupled"
        in _resolve("us_federal", "macrs_5", (2036,), **kw).flags
    )
    assert (
        "state_bonus_decoupled" not in _resolve("us_federal", "macrs_5", (), **kw).flags
    )


def test_a_purchase_that_names_no_asset_is_spread_as_the_first_build_is():
    fin = FinanceInputs(
        financial_close=date(2026, 1, 1),
        tax_losses="offset_other_income",
        acquisition_date=date(2026, 6, 1),
        state_rate=0.0,
        depreciation_class_by_asset={"bess": "cca_43.1", "pv": "cca_43.1"},
    )
    assets = [BESS, OwnerAsset("pv", "solar", 3000.0)]
    res = resolve_tax_layers(
        PACK["ca_federal"], fin, assets, date(2028, 1, 1), purchases={"spares": (2034,)}
    )
    assert [(name, y, c.name, c.share) for name, y, c in res.layers[0].later] == [
        ("spares", 2034, "bess:cca_43.1", 0.25),
        ("spares", 2034, "pv:cca_43.1", 0.75),
    ]


@pytest.mark.parametrize("acquired", [date(2027, 1, 1), date(2030, 6, 1), None])
def test_a_declining_line_of_the_business_case_is_held_to_the_window(acquired):
    """In the window as set; after it straight-line, with the line on the sheet; without the date the tax
    is not established."""
    from openpyxl import Workbook

    from services.results_workbook.business_case import write_business_case_sheet
    from tests.test_business_case_engine import _capex, _ic, _inputs
    from services.finance.business_case import build_business_case

    ic = _ic(
        tax_pack_id="eu_de",
        hebesatz_pct=400.0,
        acquisition_date=acquired,
        depreciation_class_by_asset={"pv": "afa_20", "battery": "afa_10"},
    )
    line = _capex(depreciation="declining_balance", rate=0.2, life_years=8.0)
    result = run_case(build_business_case(ic, _inputs(line), {}).case, PACK["eu_de"])
    said = [w for w in map(write_off_words, result.flags) if w]
    if acquired is None:
        assert result.tax is None
        assert "tax_input_missing:acquisition_date" in result.reasons["tax"]
        return
    if acquired.year == 2027:
        assert said == []
        return
    assert said == [
        "The tax write-off set for “plant” is not available for a purchase on 1 June 2030: "
        "straight-line over 8 years is used instead."
    ]
    book = Workbook()
    report = {"basis": {"label": "b"}, "flags": result.flags}
    write_business_case_sheet(book, report, {"stale": False})
    rows = [row[:2] for row in book["Business case"].iter_rows(values_only=True)]
    assert ("Caveat", said[0]) in rows


def test_a_business_case_with_a_german_declining_line_reads_out_of_date_once():
    from services.business_case.runner import config_digest, line_rules, staleness

    raw = {
        "inputs": {"lines": [{"name": "plant", "depreciation": "declining_balance"}]}
    }
    old = {"inputs_digest": config_digest(raw), "ic_assumptions_hash": "k"}
    now = dict(inputs_raw=raw, ic_current=("k", None))
    assert staleness(old, **now, tax_pack_id="eu_de")["changed"] == ["case_rules"]
    assert staleness(old, **now, tax_pack_id="us_federal")["stale"] is False
    new = {**old, "case_rules": line_rules(raw, "eu_de")}
    assert staleness(new, **now, tax_pack_id="eu_de")["stale"] is False
    plain = {"inputs": {"lines": [{"name": "plant", "depreciation": "straight_line"}]}}
    assert line_rules(plain, "eu_de") == {} == line_rules(None, "eu_de")


def test_a_staged_asset_is_judged_by_its_own_years_alone():
    """The case is bought in May 2023, between two German windows; `bess` is a stage of a later year, so no line
    speaks of a first purchase of it in 2023."""
    case = _case(
        fin_over={
            "tax_pack_id": "eu_de",
            "hebesatz_pct": 400.0,
            "acquisition_date": date(2023, 5, 1),
            "depreciation_class_by_asset": {"pv": "db_0.1_20", "bess": "db_0.1_20"},
        }
    )
    flags = run_case(case, PACK["eu_de"]).flags
    assert "depreciation_class_closed:pv:2023-05-01:afa_20" in flags
    assert [f for f in flags if f.startswith("depreciation_class_closed:bess")] == [
        "depreciation_class_closed:bess:2035:afa_20"
    ]


def test_the_german_windows_hold_the_figures_of_their_acts():
    pack = PACK["eu_de"]
    now, *earlier = [pack.rule("degressive_afa"), *pack.earlier["degressive_afa"]]
    assert [
        (
            w.value["acquired_from"],
            w.value["acquired_to"],
            w.value["multiple_of_sl"],
            w.value["max_rate"],
        )
        for w in (now, *earlier)
    ] == [
        ("2025-07-01", "2027-12-31", 3.0, 0.30),
        ("2024-04-01", "2024-12-31", 2.0, 0.20),
        ("2020-01-01", "2022-12-31", 2.5, 0.25),
    ]
