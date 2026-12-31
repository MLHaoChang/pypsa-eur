# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Costs in another money year than the case's are converted once, in the case builder (owner decisions
MONEY-YEAR-2 and MONEY-YEAR-3; `.scratch/claude-money-year-2/handoff.md`; GK finance's conditions).

The IPP plant is the shipped case with two money years: its pack prices are 2025 EUR, the case is 2030 EUR."""

from __future__ import annotations

import copy
import dataclasses
from types import SimpleNamespace

import pytest

from project_templates import eh_templates as T
from services.asset_schema import provenance
from services.finance import money_text as T_
from services.finance.case import ExtraOwnerAsset, FinanceRefused, TemplateLine
from services.finance.money_year import in_money_of
from tests.test_eh_ipp import TID, _case, _module_backend, _solve  # noqa: F401  (fixture)

F5 = 1.02**5
#: The IPP case with its money years left as they were read before (nothing converted).
UNCONVERTED = {
    "project_post_tax_npv": 33245613.50,
    "equity_post_tax_npv": 8488146.14,
}
#: Hand-applied on the unconverted case: every part and the fixed O&M lines x 1.02^5. With END-VALUE-1 the end value,
#: 7 367 350.56 after tax above, is x 1.02^5 as well: 8 134 150.33.
CONVERTED = {
    "project_post_tax_npv": 23419193.40,
    "equity_post_tax_npv": -1433841.55,
}


@pytest.fixture(scope="module")
def ipp(_module_backend):  # noqa: F811
    n, cfg, _da = _solve(T.solver_config(TID))
    return n, cfg


@pytest.fixture
def stamps(ipp):
    """The network's provenance, restored after a test that edits it."""
    n, _cfg = ipp
    kept = copy.deepcopy(n.meta)
    yield n.meta["asset_params"]
    n.meta = kept


@pytest.fixture
def variable_cost(ipp):
    """2 EUR per MWh on the wind farm, for the case alone: the solve stays as it was."""
    n, _cfg = ipp
    was = n.generators.at["wind_farm", "marginal_cost"]
    n.generators.loc["wind_farm", "marginal_cost"] = 2.0
    yield
    n.generators.loc["wind_farm", "marginal_cost"] = was


def _fin(cfg, **over):
    return {**cfg.finance, **over}


def _costs(case):
    return {(a.name, p.name): p.overnight_cost for a in case.assets for p in a.parts}


def _fom(case, side="templates"):
    return {
        ln.source_id: ln.amount
        for t in getattr(case, side)
        for ln in t.lines
        if ln.stream == "fom"
    }


def _block(case):
    from services.finance.report import _money_conversion_block

    return _money_conversion_block(case)


def _records(case, converted=True):
    return {
        (c.asset, c.item): c
        for c in case.money_conversions
        if (c.converted is not None) is converted
    }


# ── the formula ──────────────────────────────────────────────────────────────


def test_one_million_of_2025_is_1_104_million_of_2030():
    assert in_money_of(1e6, 2025, 2030, 0.02) == pytest.approx(1104080.80, abs=0.01)
    assert in_money_of(1e6, 2030, 2030, None) == 1e6
    assert in_money_of(None, 2025, 2030, 0.02) is None
    assert in_money_of(1e6, 2025, 2030, None) is None  # no rate is not 0 %


# ── the plant ────────────────────────────────────────────────────────────────


def test_the_years_agree_and_every_figure_stays(ipp):
    n, cfg = ipp
    case, res = _case(n, cfg, _fin(cfg, currency_year=2025))
    assert case.money_conversions == ()
    for k, v in UNCONVERTED.items():
        assert res.metrics[k] == pytest.approx(v, abs=0.01)
    assert res.metrics["project_post_tax_irr"] == pytest.approx(0.0986911, abs=1e-7)
    assert sum(a.overnight_cost for a in case.assets) == pytest.approx(
        103101624.83, abs=0.01
    )


def test_the_plant_is_converted_part_by_part_with_its_upkeep(ipp):
    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    case, res = _case(n, cfg)
    assert _costs(case) == pytest.approx({k: v * F5 for k, v in _costs(before).items()})
    assert _fom(case) == pytest.approx({k: v * F5 for k, v in _fom(before).items()})
    for a in case.assets:
        assert a.overnight_cost == pytest.approx(sum(p.overnight_cost for p in a.parts))

    # Only the costs move: prices, bills and the variable O&M are the case's own money.
    def rest(c):
        return [
            (ln.key, ln.amount)
            for t in c.templates
            for ln in t.lines
            if ln.stream != "fom"
        ]

    assert rest(case) == rest(before)
    for k, v in CONVERTED.items():
        assert res.metrics[k] == pytest.approx(v, abs=0.01)


def test_each_converted_cost_keeps_its_original_year_and_rate(ipp):
    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    case, _ = _case(n, cfg)
    got = _records(case)
    assert set(got) == {
        ("wind_farm", "investment"), ("wind_farm", "fixed_om"), ("pv_plant", "investment"),
        ("pv_plant", "fixed_om"),
    }  # fmt: skip
    r = got["wind_farm", "investment"]
    assert r.amount == pytest.approx(_costs(before)["wind_farm", "investment"])
    assert (r.currency, r.money_year, r.to_year, r.rate) == ("EUR", 2025, 2030, 0.02)
    assert r.converted == pytest.approx(r.amount * F5)
    # The pack records no money year for upkeep: it is the investment's, said so.
    assert got["wind_farm", "fixed_om"].note == "year_from_investment"
    assert _records(case, converted=False) == {}


def test_a_second_build_gives_the_same_case(ipp):
    from services.results.finance_case import finance_case_hash

    n, cfg = ipp
    meta = copy.deepcopy(n.meta)
    first, second = _case(n, cfg)[0], _case(n, cfg)[0]
    assert finance_case_hash(first) == finance_case_hash(second)
    assert n.meta == meta and n.generators.at[
        "wind_farm", "overnight_cost"
    ] == pytest.approx(_costs(first)["wind_farm", "investment"] / F5 / 60.0)


@pytest.mark.parametrize("edit", ["typed_cost", "typed_upkeep", "other_source"])
def test_upkeep_without_a_year_moves_only_with_its_own_pack_investment(
    ipp, stamps, edit
):
    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    if edit == "typed_cost":
        provenance.mark_customised(n, "Generator", "wind_farm", ["overnight_cost"])
    elif edit == "typed_upkeep":
        provenance.mark_customised(n, "Generator", "wind_farm", ["fom_cost"])
    else:
        stamps["Generator"]["wind_farm"]["fom_cost"]["source"] = "another source"
    case, _ = _case(n, cfg)
    wind, pv = "fom:Generator:wind_farm", "fom:Generator:pv_plant"
    assert _fom(case)[wind] == pytest.approx(_fom(before)[wind])
    assert _fom(case)[pv] == pytest.approx(_fom(before)[pv] * F5)
    assert (
        _records(case, converted=False)["wind_farm", "fixed_om"].note == "no_money_year"
    )


def test_upkeep_in_another_currency_is_still_named_after_the_investment_is_typed(
    ipp, stamps
):
    """The user follows the warning for the purchase cost only: the upkeep still counts GBP as EUR."""
    n, cfg = ipp
    for field in ("overnight_cost", "fom_cost"):
        stamps["Generator"]["wind_farm"][field].update(currency="GBP")
    provenance.mark_customised(n, "Generator", "wind_farm", ["overnight_cost"])
    case, _ = _case(n, cfg)
    assert (
        _records(case, converted=False)["wind_farm", "fixed_om"].note
        == "other_currency"
    )
    assert "wind farm" in _block(case)["warning"]


def test_a_cost_in_another_currency_or_of_an_unknown_one_stays_and_is_named(
    ipp, stamps
):
    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    stamps["Generator"]["wind_farm"]["overnight_cost"]["currency"] = "GBP"
    stamps["Generator"]["pv_plant"]["overnight_cost"]["source"] = "a note"
    case, _ = _case(n, cfg)
    for name, why in (("wind_farm", "other_currency"), ("pv_plant", "no_currency")):
        assert _costs(case)[name, "investment"] == _costs(before)[name, "investment"]
        assert _records(case, converted=False)[name, "investment"].note == why


@pytest.mark.parametrize(
    "year", [2030, 2024, None], ids=["same_year", "other_year", "no_year"]
)
@pytest.mark.parametrize("case_year", [2030, None])
def test_another_currency_is_named_whatever_the_years(ipp, stamps, year, case_year):
    """GK finance: a 2024 GBP price in a 2024 EUR case is read as EUR, and must not look right."""
    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    entry = stamps["Generator"]["wind_farm"]["overnight_cost"]
    entry.update(currency="GBP", currency_year=year)
    stamps["Generator"]["wind_farm"]["fom_cost"].update(
        currency="GBP", currency_year=year
    )
    case, res = _case(n, cfg, _fin(cfg, currency_year=case_year))
    kept = _records(case, converted=False)
    assert (
        _costs(case)["wind_farm", "investment"]
        == _costs(before)["wind_farm", "investment"]
    )
    per_kw = n.generators.at["wind_farm", "overnight_cost"] / 1000
    r = kept["wind_farm", "investment"]
    assert (r.note, r.currency, r.price) == (
        "other_currency",
        "GBP",
        (pytest.approx(per_kw), "per kW"),
    )
    assert kept["wind_farm", "fixed_om"].note == "other_currency"
    assert kept["wind_farm", "fixed_om"].price[1] == "per kW per year"
    warning = _block(case)["warning"]
    assert warning.startswith(
        "“wind farm” has its costs in GBP, but this case is in EUR."
    )
    assert f"{T_.number(per_kw)} GBP per kW and " in warning and "in EUR." in warning
    # A figure is still given, and the warning is not in the case hash (GK finance: a warning is enough).
    assert res.metrics["project_post_tax_npv"] is not None


def test_a_regional_pack_price_without_a_currency_is_not_read_as_eur():
    from services.results.case_money import _stamp_money

    of = lambda source: _stamp_money({"source": source, "currency_year": 2024}).currency  # noqa: E731
    assert of("generic_defaults@2026-10#abc") == "EUR"
    assert of("generic_defaults@2026-10+uk#abc") is None


def test_kept_equipment_upkeep_is_converted_on_the_site_as_it_stands_too(ipp):
    """An asset on both sides must not leave a difference between them."""
    from services.results.case_money import to_case_money

    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    from models.finance import FinanceInputs

    owned = [("Generator", "wind_farm")]
    out = to_case_money(
        n, owned, before.assets, before.templates, before.templates,
        FinanceInputs.model_validate(cfg.finance), 2030,
    )  # fmt: skip
    assert out.templates == out.counterfactual != before.templates


# ── no figure, with the reason ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "over,code",
    [
        ({"escalation": {"opex": 0.02, "fuel": 0.02, "tariff": 0.02, "ppa": 0.02, "export": 0.02}},
         "escalation_missing:capex"),
        ({"price_basis": "real"}, "money_year_real_basis"),
        ({"currency_year": 2031}, "money_year_after_base_year:2031:2030"),
    ],
    ids=["no_rate", "real_basis", "after_base_year"],
)  # fmt: skip
def test_a_conversion_that_cannot_be_made_gives_no_figure(ipp, over, code):
    n, cfg = ipp
    with pytest.raises(FinanceRefused) as exc:
        _case(n, cfg, _fin(cfg, **over))
    assert exc.value.code == code
    assert "“wind farm”" in str(exc.value) and "2025 money" in str(exc.value)


def test_the_same_inputs_run_when_no_conversion_is_due(ipp, stamps):
    n, cfg = ipp
    case, _ = _case(n, cfg, _fin(cfg, currency_year=2025, price_basis="real"))
    assert case.money_conversions == ()
    for assets in stamps.values():
        for fields in assets.values():
            for e in fields.values():
                if e.get("currency_year"):
                    e["currency_year"] = 2031
    case, _ = _case(n, cfg, _fin(cfg, currency_year=2031))
    assert case.money_conversions == ()


@pytest.mark.parametrize(
    "stamp, reason",
    [
        ({"currency": "EUR", "currency_year": 2025}, "variable_cost"),
        ({"currency": "GBP", "currency_year": 2030}, "other_currency"),
        ({"currency": "EUR", "currency_year": 2030}, None),
        ({"currency": "EUR"}, None),
    ],
    ids=["other_year", "other_currency", "case_money", "no_year"],
)
def test_a_variable_cost_of_another_year_is_used_as_recorded_and_named(
    ipp, stamps, variable_cost, stamp, reason
):
    """GK finance on #3427: neither converted nor named, it looked like the case's own money."""
    n, cfg = ipp
    comp, name = "Generator", "wind_farm"
    before, res = _case(n, cfg)
    paid = {
        ln.source_id for t in before.templates for ln in t.lines if ln.stream == "vom"
    }
    assert paid == {"opex:Generator:wind_farm"}
    entry = {"source": "a price list", **stamp}
    stamps[comp].setdefault(name, {})["marginal_cost"] = entry
    case, after = _case(n, cfg)
    assert after.metrics == res.metrics and case.templates == before.templates
    got = _records(case, converted=False).get((name, "marginal_cost"))
    if reason is None:
        assert got is None
        return
    assert got.note == reason
    text = next(r["text"] for r in _block(case)["kept"] if r["item"] == "marginal_cost")
    asset = T_.asset(name)
    if reason == "other_currency":
        assert (
            text
            == f"{asset}, variable cost: priced in GBP, so it is not converted to 2030 money"
        )
        assert "GBP per MWh" in _block(case)["warning"]
    else:
        assert (
            text
            == f"{asset}, variable cost: recorded in 2025 money, and the case does not convert variable costs"
        )


def test_only_variable_costs_that_the_case_pays_are_named(ipp, stamps, variable_cost):
    n, cfg = ipp
    old = {"source": "a price list", "currency": "EUR", "currency_year": 2025}
    kept = n.generators.copy()
    n.generators["start_up_cost"] = 7.0
    n.generators["shut_down_cost"] = 0.0
    for name in ("wind_farm", "pv_plant"):  # the panels have no running cost line
        stamps["Generator"][name].update(start_up_cost=old, shut_down_cost=old)
    try:
        case, _ = _case(n, cfg)
    finally:
        n.generators["start_up_cost"] = kept["start_up_cost"]
        n.generators["shut_down_cost"] = kept["shut_down_cost"]
    rows = [r for r in _block(case)["kept"] if r["reason"] == "variable_cost"]
    assert [(r["asset"], r["item_text"], r["amount"]) for r in rows] == [
        ("wind_farm", "start-up cost", 7.0)
    ]


def test_a_case_that_states_no_money_year_converts_nothing_and_names_the_years(ipp):
    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    case, _ = _case(n, cfg, _fin(cfg, currency_year=None))
    assert _costs(case) == _costs(before) and _fom(case) == _fom(before)
    r = _records(case, converted=False)["wind_farm", "investment"]
    assert (r.money_year, r.note) == (2025, "no_case_year")


# ── the grid equipment ───────────────────────────────────────────────────────


def _transformer(**over):
    kw = dict(
        name="campus:TR#1", kind="transformer", basis="lump", quantity=2.0, build_year=2030,
        parts=[{"name": "investment", "upfront_per_unit": 1e6, "lifetime": 40.0, "fom_share": 0.015}],
        source="campus_study", source_hash="0123456789abcdef", money_year=2025,
    )  # fmt: skip
    return ExtraOwnerAsset(**{**kw, **over})


def _case_with(n, cfg, extras, fin=None):
    import routers.results as R
    from models.finance import FinanceInputs
    from services.results.finance_case import build_finance_case
    from tests import test_eh_ipp as I

    return build_finance_case(
        n, cfg, FinanceInputs.model_validate(fin or cfg.finance), result_df=R._result_df,
        lost_load=I._STATE.get("last_lost_load"), extra_assets=(extras,),
    )  # fmt: skip


def test_the_grid_equipment_its_upkeep_and_its_renewals_are_converted(ipp):
    from services.finance.case import CampusRenewal

    n, cfg = ipp
    e = _transformer(
        renewals=(CampusRenewal("investment", 2045, 2e6, "campus:TR#2", None),), service_to=2045.0,
    )  # fmt: skip
    case = _case_with(n, cfg, e)
    got = next(a for a in case.assets if a.name == e.name)
    assert got.overnight_cost == pytest.approx(2e6 * F5)
    fom = next(
        ln.amount
        for ln in case.templates[0].lines
        if ln.key == f"extra_asset_fom:{e.name}"
    )
    assert fom == pytest.approx(-0.015 * 2e6 * F5)
    kept = case.extra_assets[0]
    assert kept.renewals[0].amount == pytest.approx(2e6 * F5)
    assert kept.money_year is None  # in the case's money now: nothing converts it again
    rec = _records(case)
    assert rec[e.name, "investment"].amount == pytest.approx(2e6)
    assert (e.name, "investment, bought 2045") in rec
    assert rec[e.name, "fixed_om"].amount == pytest.approx(0.015 * 2e6)


def test_grid_equipment_in_the_cases_money_keeps_the_case_hash(ipp):
    from services.results.finance_case import finance_case_hash

    n, cfg = ipp
    fin = _fin(cfg, currency_year=2025)
    same, unsaid = _transformer(), _transformer(money_year=None)
    a, b = _case_with(n, cfg, same, fin), _case_with(n, cfg, unsaid, fin)
    assert finance_case_hash(a) == finance_case_hash(b) and a.money_conversions == ()


def test_grid_equipment_alone_refuses_without_a_rate(ipp, stamps):
    n, cfg = ipp
    stamps.clear()
    fin = _fin(
        cfg,
        escalation={k: v for k, v in cfg.finance["escalation"].items() if k != "capex"},
    )
    with pytest.raises(FinanceRefused) as exc:
        _case_with(n, cfg, _transformer(), fin)
    assert (
        exc.value.code == "escalation_missing:capex"
        and "“TR #1” is in 2025 money" in str(exc.value)
    )


def _fom_template(period, amount):
    line = TemplateLine(
        key="fom",
        esc_class="opex",
        stream="fom",
        amount=-amount,
        source="asset",
        source_id="k",
        period=period,
    )
    return SimpleNamespace(lines=(line,))


@pytest.mark.parametrize(
    "amounts,said",
    [
        ((5.0,), [(None, 5.0)]),
        ((5.0, 5.0), [(None, 5.0)]),
        ((5.0, 7.0), [("p0", 5.0), ("p1", 7.0)]),
    ],
)
def test_upkeep_is_recorded_once_unless_the_periods_differ(amounts, said):
    from services.results import case_money as C

    templates = [_fom_template(f"p{i}", v) for i, v in enumerate(amounts)]
    up = C._Upkeep(C._Money(2025, "EUR"), "due", 1.1)
    fin = SimpleNamespace(currency_year=2030, escalation={"capex": 0.02})
    got = C._upkeep_records("bess", "k", up, templates, fin)
    assert [(r.period, r.amount) for r in got] == said
    assert [r.converted for r in got] == pytest.approx([v * 1.1 for _p, v in said])


@pytest.mark.parametrize("year", ["2025", 2025.0, True, None])
def test_a_stamp_whose_year_is_not_a_whole_number_records_none(year):
    from services.results.case_money import _stamp_money

    assert (
        _stamp_money({"source": "x", "currency": "eur", "currency_year": year}).year
        is None
    )


_PACK = {"source": "pack", "currency": "EUR", "currency_year": 2025}
_FROM_INVESTMENT = (2025, "EUR", "year_from_investment")


@pytest.mark.parametrize(
    "fom,inv,want",
    [
        ({"source": "pack"}, _PACK, _FROM_INVESTMENT),
        ({"source": "pack", "currency": "EUR"}, _PACK, _FROM_INVESTMENT),
        (
            {"source": "pack", "currency": "EUR"},
            {"source": "pack", "currency_year": 2025},
            _FROM_INVESTMENT,
        ),
        ({**_PACK, "currency_year": 2020}, _PACK, (2020, "EUR", None)),
        ({"source": "pack", "currency": "GBP"}, _PACK, (None, "GBP", None)),
        ({"currency": "EUR"}, {**_PACK, "source": None}, (None, "EUR", None)),
        ({"source": "pack", "currency": "EUR"}, None, (None, "EUR", None)),
        ({"source": "pack"}, {"source": "pack", "currency": "EUR"}, (None, None, None)),
        (None, _PACK, (None, None, None)),
    ],
)
def test_where_the_upkeep_of_a_single_part_asset_takes_its_money_from(fom, inv, want):
    from services.results.case_money import _upkeep_money

    got = _upkeep_money({"fom_cost": fom, "overnight_cost": inv})
    assert (got.year, got.currency, got.note) == want


_FIN = SimpleNamespace(
    currency="EUR", currency_year=2030, escalation={}, price_basis="nominal"
)


@pytest.mark.parametrize("shares", [None, (), (0.0,), (None,)])
def test_upkeep_of_an_asset_priced_by_parts_without_shares_has_no_known_year(
    ipp, monkeypatch, shares
):
    """No part to follow: the pack years of the parts say nothing about the upkeep."""
    from services.results import case_money as C

    n, _cfg = ipp
    parts = shares and [
        SimpleNamespace(name="investment", fom_share=v, upfront_per_unit=1e5)
        for v in shares
    ]
    monkeypatch.setattr(C, "has_parts", lambda *_: True)
    monkeypatch.setattr(C, "upfront_parts", lambda *_: parts)
    up = C._upkeep(n, "Generator", "wind_farm", _FIN)
    assert (up.money.year, up.why, up.factor) == (None, "no_money_year", 1.0)


def test_the_upkeep_of_parts_from_two_years_follows_their_money(ipp, monkeypatch):
    """1 % of 300 EUR of 2025 and 1 % of 100 EUR of 2030: (300 x 1.02^5 + 100) / 400."""
    from services.results import case_money as C

    n, _cfg = ipp
    parts = [
        SimpleNamespace(name=name, fom_share=0.01, upfront_per_unit=cost)
        for name, cost in (("old", 300.0), ("new", 100.0))
    ]
    stamps = {
        k: {**_PACK, "currency_year": y} for k, y in (("old", 2025), ("new", 2030))
    }
    monkeypatch.setattr(C, "has_parts", lambda *_: True)
    monkeypatch.setattr(C, "upfront_parts", lambda *_: parts)
    monkeypatch.setattr(C, "_part_field", lambda _c, part: part)
    monkeypatch.setattr(C.provenance, "get", lambda *_: stamps)
    fin = SimpleNamespace(**{**vars(_FIN), "escalation": {"capex": 0.02}})
    up = C._upkeep(n, "Generator", "wind_farm", fin)
    assert up.factor == pytest.approx((300 * F5 + 100) / 400)


def test_an_asset_that_pays_no_upkeep_needs_no_conversion(ipp):
    """Its pack stamp is from 2025 and there is no rate, but there is no amount to convert."""
    from services.results.case_money import to_case_money

    n, _cfg = ipp
    got = to_case_money(n, [("Generator", "wind_farm")], [], [], [], _FIN, 2030)
    assert got.conversions == ()


def test_upkeep_of_a_component_the_app_does_not_price_is_left_alone(ipp):
    from services.finance.case import Template
    from services.results.case_money import to_case_money

    key = "fom:SubNetwork:t1"
    line = TemplateLine("fom", "fom", -5.0, "opex", source="asset", source_id=key)
    case = (Template(2030, (line,)),)
    got = to_case_money(ipp[0], [("SubNetwork", "t1")], [], case, [], _FIN, 2030)
    assert (got.templates, got.conversions) == (case, ())


def test_an_unknown_upkeep_amount_stays_unknown():
    from services.finance.case import Template
    from services.results import case_money as C

    line = TemplateLine("fom", "fom", None, "opex", source="asset", source_id="wind")
    due = C._Upkeep(C._Money(2025, "EUR"), C._DUE, F5)
    got = C._upkeep_lines(Template(2030, (line,)), {"wind": due})
    assert got.lines == (line,)


def test_an_asset_without_an_upkeep_figure_shows_no_unit_price(ipp, monkeypatch):
    from services.results import case_money as C

    wind = (ipp[0], "Generator", "wind_farm", "fom_cost")
    assert C._stated_price(*wind) is not None
    monkeypatch.setattr(C, "number", lambda _v: None)
    assert C._stated_price(*wind) is None


@pytest.mark.parametrize(
    "unit,want",
    [("EUR/kW", (2.0, "per kW")), ("EUR", None), ("USD/kW", None), ("%", None)],
)
def test_only_a_price_in_eur_per_something_is_shown(ipp, monkeypatch, unit, want):
    from services.results import case_money as C

    row = {"overnight_cost": {"unit": unit, "scale": 0.001}}
    monkeypatch.setattr(C, "cost_units", lambda *_: row)
    monkeypatch.setattr(C, "number", lambda _v: 2000.0)
    assert C._stated_price(ipp[0], "Generator", "wind_farm", "overnight_cost") == want


def test_an_asset_without_parts_keeps_its_cost(ipp):
    """Nothing to convert part by part: the total is not rebuilt as the sum of no parts."""
    from services.finance.case import AssetFinance
    from services.results.case_money import _converted_asset

    a = AssetFinance("wind_farm", "Generator", 5e6, 25.0)
    assert _converted_asset(ipp[0], a, _FIN, []) == (a, [])


# ── stored results ───────────────────────────────────────────────────────────


def _key(n, cfg, **over):
    import threading

    import routers.results as R

    return R._ic_assumptions(
        dataclasses.replace(cfg, finance=_fin(cfg, **over)), n, lock=threading.RLock()
    )[1]


def test_a_stored_case_with_a_conversion_due_goes_out_of_date(ipp, stamps):
    n, cfg = ipp
    parts = _key(n, cfg)
    assert parts["money_years"]
    assert "money_years" not in _key(n, cfg, currency_year=2025)
    assert "money_years" not in _key(n, cfg, currency_year=None)
    # A case that now gives no figure gave one before: it goes out of date too.
    assert _key(n, cfg, price_basis="real")["money_years"] == parts["money_years"]
    stamps["Generator"]["wind_farm"]["overnight_cost"]["currency_year"] = 2024
    assert _key(n, cfg)["money_years"] != parts["money_years"]


def test_a_case_without_finance_inputs_or_currency_year_has_no_money_part(ipp):
    from services.results.case_money import money_years_digest

    n, _cfg = ipp
    commercial = {
        "value_flows": {
            "asset_owners": [{"component": "Generator", "asset_id": "wind_farm"}]
        }
    }
    assert money_years_digest(n, commercial, None) is None
    assert (
        money_years_digest(n, commercial, SimpleNamespace(currency_year=None)) is None
    )


def test_owners_the_app_cannot_price_add_no_money_part(ipp):
    from services.results.case_money import money_years_digest

    fin = SimpleNamespace(**{**vars(_FIN), "escalation": {"capex": 0.02}})
    owners = [
        {"component": "SubNetwork", "asset_id": "t1"},
        {"component": "Generator", "asset_id": ["wind_farm"]},
        {"component": "Generator", "asset_id": "no_longer_in_the_network"},
        "wind_farm",
    ]
    commercial = {"value_flows": {"asset_owners": owners}}
    assert money_years_digest(ipp[0], commercial, fin) is None


def test_the_money_part_reads_upkeep_only_where_there_is_some(ipp, monkeypatch):
    from services.results import case_money

    n = ipp[0]
    fin = SimpleNamespace(**{**vars(_FIN), "escalation": {"capex": 0.02}})
    owners = [{"component": "Generator", "asset_id": "wind_farm"}]
    commercial = {"value_flows": {"asset_owners": owners}}
    monkeypatch.setattr(
        "services.finance.investment_case_runner.json_digest", lambda d: d
    )

    def names():
        return [
            c[2] for c in case_money.money_years_digest(n, commercial, fin)["costs"]
        ]

    assert names() == ["fixed_om", "investment"]
    fom = n.generators.at["wind_farm", "fom_cost"]
    try:
        n.generators.at["wind_farm", "fom_cost"] = 0.0
        assert names() == ["investment"]
    finally:
        n.generators.at["wind_farm", "fom_cost"] = fom


def test_the_money_part_leaves_out_a_part_that_costs_nothing(ipp, monkeypatch):
    from services.results import case_money

    n = ipp[0]
    fin = SimpleNamespace(**{**vars(_FIN), "escalation": {"capex": 0.02}})
    owners = [{"component": "Generator", "asset_id": "wind_farm"}]
    commercial = {"value_flows": {"asset_owners": owners}}
    monkeypatch.setattr(
        "services.finance.investment_case_runner.json_digest", lambda d: d
    )
    monkeypatch.setattr(
        case_money,
        "upfront_parts",
        lambda *_a: (SimpleNamespace(name="investment", upfront_per_unit=0.0),),
    )
    costs = case_money.money_years_digest(n, commercial, fin)["costs"]
    assert [c[2] for c in costs] == ["fixed_om"]


def test_the_money_part_holds_the_year_and_the_currency_of_each_cost(ipp, monkeypatch):
    from services.results import case_money

    n = ipp[0]
    fin = SimpleNamespace(**{**vars(_FIN), "escalation": {"capex": 0.02}})
    owners = [{"component": "Generator", "asset_id": "wind_farm"}]
    commercial = {"value_flows": {"asset_owners": owners}}
    monkeypatch.setattr(
        "services.finance.investment_case_runner.json_digest", lambda d: d
    )
    costs = case_money.money_years_digest(n, commercial, fin)["costs"]
    wind = ["Generator", "wind_farm"]
    assert [c for c in costs if c[:2] == wind] == [
        [*wind, "fixed_om", 2025, "EUR"],
        [*wind, "investment", 2025, "EUR"],
    ]


def _unowned(cfg):
    """The case with nobody named as the wind farm's owner."""
    commercial = copy.deepcopy(cfg.commercial)
    vf = commercial["value_flows"]
    vf["asset_owners"] = [o for o in vf["asset_owners"] if o["asset_id"] != "wind_farm"]
    return dataclasses.replace(cfg, commercial=commercial)


def _said(case):
    """The purchase cost named for the wind farm without an owner; None when not established."""
    flag = next(
        f
        for f in case.flags
        if f.startswith("built_without_owner") and ":wind_farm:" in f
    )
    cost = flag.rsplit(":", 1)[1]
    return float(cost) if cost else None


def test_the_cost_named_for_a_plant_without_an_owner_is_in_the_cases_money(ipp, stamps):
    """GK finance on #3433: the sentence said 83.0 m, and the case would buy the plant for 91.6 m."""
    n, cfg = ipp
    bought = _costs(_case(n, cfg)[0])["wind_farm", "investment"]
    recorded = _costs(_case(n, cfg, _fin(cfg, currency_year=2025))[0])
    assert bought == pytest.approx(recorded["wind_farm", "investment"] * F5)
    case, _ = _case(n, _unowned(cfg))
    assert _said(case) == pytest.approx(bought, abs=1.0)
    # It is no cost of this case, so the list of converted costs does not hold it.
    assert not any(c.asset == "wind_farm" for c in case.money_conversions)
    # A stored case that named the recorded cost goes out of date, also when no owned cost converts.
    del stamps["Generator"]["pv_plant"]
    del stamps["StorageUnit"]
    parts = _key(n, _unowned(cfg))
    assert parts["money_years"]
    del stamps["Generator"]["wind_farm"]
    assert _key(n, _unowned(cfg)).get("money_years") != parts["money_years"]


@pytest.mark.parametrize("why", ["no rate", "real prices"])
def test_a_plant_without_an_owner_never_refuses_the_case(ipp, stamps, why):
    """Nobody buys it: its cost in the case's money is then not established."""
    n, cfg = ipp
    for of in stamps.values():
        for name in [x for x in of if x != "wind_farm"]:
            del of[name]
    rates = cfg.finance["escalation"]
    over = (
        {"escalation": {k: v for k, v in rates.items() if k != "capex"}}
        if why == "no rate"
        else {"price_basis": "real"}
    )
    case, _ = _case(n, _unowned(cfg), _fin(cfg, **over))
    assert _said(case) is None


def test_the_comparison_site_pays_the_converted_upkeep(ipp, monkeypatch):
    from services.results import finance_case

    n, cfg = ipp
    real = finance_case.to_case_money

    def with_a_kept_asset(n_, owned, assets, templates, _none, fin, base_year):
        return real(n_, owned, assets, templates, templates, fin, base_year)

    monkeypatch.setattr(finance_case, "to_case_money", with_a_kept_asset)
    case, _ = _case(n, cfg)
    assert _fom(case)["fom:Generator:wind_farm"]
    assert _fom(case, "counterfactual") == _fom(case)


def test_a_cost_that_is_only_named_leaves_the_case_hash(ipp, stamps):
    from services.results.finance_case import finance_case_hash

    n, cfg = ipp
    before, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    stamps["Generator"]["wind_farm"]["overnight_cost"]["currency"] = "GBP"
    after, _ = _case(n, cfg, _fin(cfg, currency_year=2025))
    assert after.money_conversions and not before.money_conversions
    assert finance_case_hash(after) == finance_case_hash(before)


def test_two_unreadable_records_do_not_read_as_the_same_case(ipp, monkeypatch):
    from services.results import case_money

    owners = [{"component": "Generator", "asset_id": "wind_farm"}]
    commercial = {"value_flows": {"asset_owners": owners}}

    def key(exc):
        def fails(*_a):
            raise exc

        monkeypatch.setattr(case_money.provenance, "get", fails)
        return case_money.money_years_digest(ipp[0], commercial, _FIN)

    assert key(ValueError()) != key(KeyError())


def test_upkeep_that_stays_names_the_other_currency_first(ipp, monkeypatch):
    from services.results import case_money as C

    parts = [
        SimpleNamespace(name=p, fom_share=0.02, upfront_per_unit=1.0) for p in "ab"
    ]
    money = {"a": C._UNKNOWN, "b": C._Money(2025, "GBP")}
    monkeypatch.setattr(C, "has_parts", lambda *_a: True)
    monkeypatch.setattr(C, "upfront_parts", lambda *_a: parts)
    monkeypatch.setattr(C, "_part_field", lambda _c, p: p)
    monkeypatch.setattr(C.provenance, "get", lambda *_a: {"a": "a", "b": "b"})
    monkeypatch.setattr(C, "_stamp_money", money.get)
    up = C._upkeep(ipp[0], "Generator", "wind_farm", _FIN)
    assert (up.why, up.money.currency) == ("other_currency", "GBP")


def test_an_upkeep_line_without_an_amount_has_no_record():
    from services.finance.case import Template
    from services.results import case_money as C

    ln = TemplateLine("k", "fom", None, "opex", source="asset", source_id="k")
    up = C._Upkeep(C._Money(2025, "EUR"), C._DUE, 1.1)
    assert C._upkeep_records("bess", "k", up, (Template(2030, (ln,)),), _FIN) == []


def test_another_way_of_converting_puts_a_stored_case_out_of_date(ipp, monkeypatch):
    from services.results import case_money

    n, cfg = ipp
    parts = _key(n, cfg)
    monkeypatch.setattr(case_money, "METHOD", case_money.METHOD + 1)
    assert _key(n, cfg)["money_years"] != parts["money_years"]
    assert "money_years" not in _key(n, cfg, currency_year=2025)


@pytest.mark.parametrize("tid", sorted(T.TEMPLATE_META))
def test_only_the_template_with_two_money_years_is_touched(tid):
    from models.finance import FinanceInputs
    from services.results.case_money import money_years_digest

    raw = T.solver_config(tid)
    fin = FinanceInputs.model_validate(raw["finance"])
    due = money_years_digest(T.BUILDERS[tid](), raw["commercial"], fin)
    assert (due is not None) is (tid == TID)


# ── every reader, and the report ─────────────────────────────────────────────


def _sections(case, res):
    from services.finance.report import assemble_finance_sections

    return assemble_finance_sections(res, case).model_dump(mode="json")


def test_every_reader_takes_the_converted_costs(ipp, stamps):
    """GK finance, condition 5: the converted case is the case of the same plant typed in 2030 money, in every
    figure of the report (contingency, tax, a grant, LCOE and storage cost, terminal value, replacements)."""
    n, cfg = ipp
    fin = _fin(
        cfg,
        incentives=[
            {"kind": "grant", "rate": 0.1, "grant_tax_treatment": "reduces_basis"}
        ],
    )
    assert (
        fin["contingency_share"]
        and fin["tax_pack_id"]
        and fin["replacement_rule"] == "part_lifetimes"
    )
    assert fin["terminal_value"]["method"] == "remaining_life_annuity"
    got = _sections(*_case(n, cfg, fin))
    of = ((n.generators, ["overnight_cost", "fom_cost"]),
          (n.storage_units, ["inv_power_overnight", "inv_energy_overnight", "fom_cost"]))  # fmt: skip
    kept = [(df, cols, df[cols].copy()) for df, cols in of]
    try:
        for df, cols, was in kept:
            df[cols] = was * F5
        for assets in stamps.values():
            for fields in assets.values():
                for e in fields.values():
                    if e.get("currency_year"):
                        e["currency_year"] = 2030
        want = _sections(*_case(n, cfg, fin))
    finally:
        for df, cols, was in kept:
            df[cols] = was
    a, b = got["sections"]["project"]["payload"], want["sections"]["project"]["payload"]
    assert a.pop("money_conversion") and "money_conversion" not in b
    assert (
        a.pop("basis_statement")
        == b.pop("basis_statement")
        + ". Costs in 2025 money are converted at 2 % a year."
    )
    _same(got, want)


def _same(a, b, at=""):
    if isinstance(a, dict):
        assert a.keys() == b.keys(), at
        for k in a:
            _same(a[k], b[k], f"{at}.{k}")
    elif isinstance(a, list):
        assert len(a) == len(b), at
        for i, (x, y) in enumerate(zip(a, b)):
            _same(x, y, f"{at}[{i}]")
    elif isinstance(a, float) and isinstance(b, (int, float)):
        assert a == pytest.approx(b, rel=1e-9, abs=1e-4), at
    else:
        assert a == b, at


def test_the_report_block(ipp):
    n, cfg = ipp
    b = _block(_case(n, cfg)[0])
    assert (b["title"], b["to_year"], b["currency"], b["rate"]) == (
        "Costs converted to 2030 EUR",
        2030,
        "EUR",
        0.02,
    )
    assert b["assumed"] is b["sized_as_recorded"] is True
    assert b["kept"] == [] and b["warning"] is None
    assert (
        "its capex escalation of 2 % a year" in b["lead"]
        and "the default capex" in b["lead_default_rate"]
    )
    rows = {(r["asset"], r["item"]): r for r in b["converted"]}
    assert len(rows) == 4
    wind, fom = rows["wind_farm", "investment"], rows["wind_farm", "fixed_om"]
    assert (wind["item_text"], fom["item_text"]) == ("investment", "yearly fixed O&M")
    assert (wind["currency"], wind["money_year"], wind["year_from_investment"]) == (
        "EUR",
        2025,
        False,
    )
    assert (
        wind["converted"] == pytest.approx(wind["amount"] * F5)
        and fom["year_from_investment"] is True
    )


def test_a_case_of_typed_costs_has_no_block(ipp, stamps):
    n, cfg = ipp
    stamps.clear()
    case, res = _case(n, cfg)
    assert case.money_conversions == ()
    assert (
        "money_conversion" not in _sections(case, res)["sections"]["project"]["payload"]
    )


def test_converted_grid_equipment_keeps_its_price_as_passed(ipp, stamps):
    from services.finance.report import _extra_assets_block

    n, cfg = ipp
    stamps.clear()  # only the grid equipment is converted
    case = _case_with(n, cfg, _transformer())
    (row,) = _extra_assets_block(case)
    assert row["parts"][0]["upfront_per_unit_as_passed"] == pytest.approx(1e6)
    assert row["overnight_cost"] == pytest.approx(2e6 * F5)
    assert (
        row["money_year"]
        == "upfront costs in 2025 EUR, converted to 2030 EUR at 2 % a year (assumed)"
    )
    # The sizing did not choose it on these costs, so the block does not say so.
    assert (
        _block(case)["sized_as_recorded"] is False
        and "sizing" not in _block(case)["lead"]
    )


def test_the_ledger_states_the_year_the_pack_stamps(ipp):
    from project_templates.eh_ipp import _ledger

    n, _cfg = ipp
    row = next(r for r in _ledger() if r["item"] == "equipment costs' money year")
    years = {e["currency_year"] for a in n.meta["asset_params"].values() for f in a.values() for e in f.values()
             if e.get("currency_year")}  # fmt: skip
    assert years == {2025}
    assert row["value"].startswith("2025 EUR, converted to 2030 EUR")
