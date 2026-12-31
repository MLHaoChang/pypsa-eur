# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Money stamps and stored `money_conversion` blocks that a project file can hold but the app never writes: a cost
with an unreadable stamp counts as recorded without a money year or currency, and a reader leaves out what it
cannot read (MONEY-YEAR-2; `test_case_money_year.py`)."""

from __future__ import annotations

import copy
import json

import pytest

from services.asset_schema import provenance
from services.finance import money_text as MT
from services.finance.case import FinanceRefused
from tests.test_case_money_year import _block, _case, _costs, _fin, _key, _records
from tests.test_case_money_year import ipp, stamps  # noqa: F401  (fixtures)
from tests.test_eh_ipp import _module_backend  # noqa: F401  (fixture)

HALF = "\ud800"  # half of a surrogate pair: no answer can carry it


def _sendable(x) -> str:
    text = json.dumps(x, ensure_ascii=False, allow_nan=False)
    text.encode("utf-8")
    return text


# ── the stamps in the network file ───────────────────────────────────────────


@pytest.mark.parametrize(
    "year",
    [0, 1899, 2201, 10**9, -(10**9), 10**400, "2025", 2025.0, [2025], {}],
    ids=lambda y: str(y)[:12],
)
def test_a_year_out_of_range_is_not_recorded(ipp, stamps, year):  # noqa: F811
    n, cfg = ipp
    recorded = _costs(_case(n, cfg, _fin(cfg, currency_year=2025))[0])
    before = _key(n, cfg)["money_years"]
    stamps["Generator"]["wind_farm"]["overnight_cost"]["currency_year"] = year
    case, _ = _case(n, cfg)
    assert (
        _costs(case)["wind_farm", "investment"] == recorded["wind_farm", "investment"]
    )
    row = _records(case, converted=False)["wind_farm", "investment"]
    assert (row.note, row.money_year) == ("no_money_year", None)
    _sendable(_block(case))
    assert _key(n, cfg)["money_years"] != before


@pytest.mark.parametrize("year", [1900, 2200])
def test_the_first_and_the_last_year_count(ipp, stamps, year):  # noqa: F811
    n, cfg = ipp
    stamps["Generator"]["wind_farm"]["overnight_cost"]["currency_year"] = year
    row = _records(_case(n, cfg)[0])["wind_farm", "investment"]
    assert row.converted == pytest.approx(row.amount * 1.02 ** (2030 - year))


@pytest.mark.parametrize(
    "currency",
    [f"EU{HALF}", "E" * 200_000, "E\x00R", 10**5000, ["EUR"], {"a": 1}, True, " "],
    ids=["half", "long", "control", "digits", "list", "mapping", "bool", "blank"],
)
@pytest.mark.parametrize("source", ["a price list", "generic_defaults@1#x"])
def test_an_unreadable_currency_is_not_recorded(ipp, stamps, currency, source):  # noqa: F811
    n, cfg = ipp
    recorded = _costs(_case(n, cfg, _fin(cfg, currency_year=2025))[0])
    entry = stamps["Generator"]["wind_farm"]["overnight_cost"]
    entry.update(currency=currency, source=source)
    case, _ = _case(n, cfg)
    assert (
        _costs(case)["wind_farm", "investment"] == recorded["wind_farm", "investment"]
    )
    row = _records(case, converted=False)["wind_farm", "investment"]
    assert (row.note, row.currency) == ("no_currency", None)
    assert len(_sendable(_block(case))) < 10_000


@pytest.mark.parametrize(
    "source", [10**5000, ["x"], {}, HALF], ids=["digits", "list", "mapping", "half"]
)
def test_an_unreadable_source_names_no_pack(ipp, stamps, source):  # noqa: F811
    n, cfg = ipp
    for field in ("overnight_cost", "fom_cost"):
        entry = stamps["Generator"]["wind_farm"][field]
        entry.pop("currency", None)
        entry["source"] = source
    case, _ = _case(n, cfg)
    kept = _records(case, converted=False)
    assert kept["wind_farm", "investment"].note == "no_currency"
    _sendable(_block(case))


@pytest.mark.parametrize("level", ["root", "class", "asset", "field"])
@pytest.mark.parametrize("damaged", [3, "text", ["a"], None], ids=str)
def test_a_level_that_is_no_mapping_reads_as_no_stamp(ipp, stamps, level, damaged):  # noqa: F811
    n, cfg = ipp
    if level == "root":
        n.meta["asset_params"] = damaged
    elif level == "class":
        stamps["Generator"] = damaged
    elif level == "asset":
        stamps["Generator"]["wind_farm"] = damaged
    else:
        stamps["Generator"]["wind_farm"]["overnight_cost"] = damaged
    assert "overnight_cost" not in provenance.get(n, "Generator", "wind_farm")
    case, _ = _case(n, cfg)
    assert ("wind_farm", "investment") not in _records(case)
    _sendable(_block(case))


def test_a_conversion_beyond_every_number_is_refused_with_the_reason(ipp, stamps):  # noqa: F811
    n, cfg = ipp
    stamps["Generator"]["wind_farm"]["overnight_cost"]["currency_year"] = 1900
    rates = {**cfg.finance["escalation"], "capex": 1e6}
    with pytest.raises(FinanceRefused) as refused:
        _case(n, cfg, _fin(cfg, escalation=rates))
    assert refused.value.code == "money_year_rate_too_high"
    assert "Escalation capex: enter a lower rate." in str(refused.value)


@pytest.mark.parametrize("cls", ["capex", "opex"])
@pytest.mark.parametrize("rate", [-1.0, -1.5, float("-inf"), float("nan")])
@pytest.mark.parametrize("year", [2025, 2030])
def test_an_escalation_that_leaves_no_price_is_refused(ipp, cls, rate, year):  # noqa: F811
    """With a conversion due (2025 prices in a 2030 case) and without one."""
    n, cfg = ipp
    rates = {**cfg.finance["escalation"], cls: rate}
    with pytest.raises(FinanceRefused) as refused:
        _case(n, cfg, _fin(cfg, escalation=rates, currency_year=year))
    assert refused.value.code == f"escalation_too_low:{cls}"
    assert f"Escalation {cls}: enter a rate above -100 %." in str(refused.value)


def test_a_steep_fall_in_prices_above_that_still_gives_a_case(ipp):  # noqa: F811
    n, cfg = ipp
    rates = {**cfg.finance["escalation"], "capex": -0.99}
    case, _ = _case(n, cfg, _fin(cfg, escalation=rates))
    row = _records(case)["wind_farm", "investment"]
    assert row.converted == pytest.approx(row.amount * 0.01**5)


def test_a_plant_outside_the_case_never_refuses_it(ipp, stamps):  # noqa: F811
    from models.finance import FinanceInputs
    from services.results.case_money import cost_in_case_money

    n, cfg = ipp
    fin = FinanceInputs.model_validate(_fin(cfg))
    case, _ = _case(n, cfg)
    wind = next(a for a in case.assets if a.name == "wind_farm")
    assert cost_in_case_money(n, wind, fin, case.base_year) is not None
    stamps["Generator"]["wind_farm"]["overnight_cost"]["currency_year"] = 1900
    high = fin.model_copy(update={"escalation": {**fin.escalation, "capex": 1e6}})
    assert cost_in_case_money(n, wind, high, case.base_year) is None


# ── the block of a stored report ─────────────────────────────────────────────


@pytest.fixture
def good(ipp, stamps):  # noqa: F811
    """A block with a converted cost and one in another currency, as the app stores it."""
    n, cfg = ipp
    stamps["Generator"]["wind_farm"]["overnight_cost"]["currency"] = "GBP"
    block = _block(_case(n, cfg)[0])
    assert block["converted"] and block["kept"] and block["warning"]
    return json.loads(json.dumps(block))


def _payloads(block):
    """What the Word report, the workbook, the assistant and its calculations say of a report with `block`."""
    from services.chat_tools import _ic_summary
    from services.finance.export_xlsx import _money_conversion_rows
    from services.reports.chapters import investment_payload

    payload = {"money_conversion": block, "currency": "EUR"}
    report = {"sections": {"project": {"status": "ok", "payload": payload}}}
    return {
        "word": investment_payload(report).get("currency_warning"),
        "xlsx": _money_conversion_rows(payload),
        "chat": _ic_summary({"status": "done"}, report).get("money"),
        "calculation": (MT.stored_block(payload) or {}).get("warning"),
    }


def test_a_block_the_app_wrote_reads_as_it_is(good):
    assert MT.stored_block({"money_conversion": good}) == good
    said = _payloads(good)
    assert said["word"] == said["calculation"] == good["warning"]
    assert said["chat"] == {"lead": good["lead"], "warning": good["warning"]}
    assert len(said["xlsx"]) == 2 + len(good["converted"]) + len(good["kept"])


@pytest.mark.parametrize(
    "block", [3, 0, "text", ["a"], True, None, {}, {"kept": 1}, {"converted": [1]}]
)
def test_a_block_that_is_none_says_nothing(block):
    assert MT.stored_block({"money_conversion": block}) is None
    assert MT.stored_block(block) is None
    assert _payloads(block) == {
        "word": None,
        "xlsx": [],
        "chat": None,
        "calculation": None,
    }


BAD = [
    None,
    3,
    "text",
    ["a"],
    {"a": 1},
    HALF,
    "x" * 200_000,
    10**5000,
    float("nan"),
    True,
]


@pytest.mark.parametrize(
    "bad",
    BAD,
    ids=lambda b: (
        f"{type(b).__name__}-{str(b)[:5]!a}"
        if not isinstance(b, int) or b < 9
        else "digits"
    ),
)
def test_any_damaged_value_leaves_a_text_that_can_be_sent(good, bad):
    keys = [(k,) for k in good]
    keys += [(rows, 0, k) for rows in ("converted", "kept") for k in good[rows][0]]
    keys += [("converted", 0), ("kept", 0)]
    for path in keys:
        block = copy.deepcopy(good)
        at = block
        for step in path[:-1]:
            at = at[step]
        at[path[-1]] = bad
        assert len(_sendable(_payloads(block))) < 20_000, path
        _sendable(MT.stored_block({"money_conversion": block}))
        if isinstance(path[-1], str):
            del at[path[-1]]
            _sendable(_payloads(block))


def test_only_the_row_that_cannot_be_read_is_left_out(good):
    n = len(good["converted"])
    good["converted"][0]["amount"] = "text"
    assert len(MT.stored_block({"money_conversion": good})["converted"]) == n - 1
    good["rate"] = "2 %"  # no sentence can be written without it
    assert MT.stored_block({"money_conversion": good})["converted"] == []


@pytest.mark.parametrize("key", ["to_year", "rate"])
def test_without_its_year_or_rate_a_block_names_no_conversion(good, key):
    block = MT.stored_block({"money_conversion": {**good, key: None}})
    assert block["converted"] == [] and block["rate"] is None
    assert (block["title"], block["lead"]) == (MT.TITLE_KEPT, None)
    assert block["kept"]
    assert (
        MT.stored_block({"money_conversion": {**good, key: None, "kept": []}}) is None
    )


@pytest.mark.parametrize(
    "key", ["asset", "item", "amount", "converted", "currency", "money_year"]
)
def test_a_converted_row_needs_each_of_its_values(good, key):
    good["converted"][0][key] = None
    n = len(good["converted"])
    assert len(MT.stored_block({"money_conversion": good})["converted"]) == n - 1


def test_a_cost_in_another_currency_needs_the_currency_and_shows_whole_prices_only(
    good,
):
    (row,) = [r for r in good["kept"] if r["reason"] == "other_currency"]
    row["price_per"] = None
    block = MT.stored_block({"money_conversion": {**good, "kept": [row]}})
    assert (block["kept"][0]["price"], block["kept"][0]["price_per"]) == (None, None)
    row["currency"] = None
    assert MT.stored_block({"money_conversion": {**good, "kept": [row]}})["kept"] == []


def test_a_stored_variable_cost_is_kept_with_its_year(good):
    row = {"asset": "wind_farm", "item": "marginal_cost", "period": None, "amount": 2.0,
           "currency": "EUR", "money_year": 2025, "reason": "variable_cost", "price": None, "price_per": None}  # fmt: skip
    (kept,) = MT.stored_block({"money_conversion": {**good, "kept": [row]}})["kept"]
    assert kept["text"] == MT.kept(row, 2030) and "2025 money" in kept["text"]
    row["money_year"] = None
    assert MT.stored_block({"money_conversion": {**good, "kept": [row]}})["kept"] == []


def test_a_stored_sentence_is_the_apps_own(good):
    """A text in the file cannot speak for the app."""
    want = copy.deepcopy(good)
    good.update(
        lead="another sentence", warning="another sentence", title="another sentence"
    )
    good["kept"][0]["text"] = good["converted"][0]["item_text"] = "another sentence"
    assert MT.stored_block({"money_conversion": good}) == want


def test_long_names_and_lists_are_cut(good):
    good["kept"] = [
        {**good["kept"][0], "asset": "a" * 5000 + str(i)} for i in range(3000)
    ]
    kept = MT.stored_block({"money_conversion": good})["kept"]
    assert len(kept) == MT.MAX_ROWS
    assert {len(r["asset"]) for r in kept} == {MT.MAX_NAME}


def test_a_project_opens_with_the_block_checked(good):
    from routers.projects import _unwrap_results_state

    def opened(block):
        payload = {"money_conversion": block, "currency": "EUR"}
        report = {"sections": {"project": {"payload": payload}}}
        read = _unwrap_results_state({"investment_case_report": report})
        return read["investment_case_report"]["sections"]["project"]["payload"]

    assert opened(copy.deepcopy(good))["money_conversion"] == good
    assert "money_conversion" not in opened(["a"])
    _sendable(opened({**good, "lead": HALF}))
    for report in (3, {"sections": 3}, {"sections": {"project": []}}):
        assert _unwrap_results_state({"investment_case_report": report}) is not None
