# SPDX-License-Identifier: MIT
"""A battery's earnings follow the capacity it has left (E5-23), each figure by hand."""

from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.finance import degradation as dg
from services.finance.case import FinanceCase, StorageYear, TemplateLine
from services.finance.engine import run_case
from services.finance.timeline import build_timeline
from tests.test_bess_degradation import CYCLING, P, _case
from tests.test_finance_basis_and_lcos import LAYER


def _applied(case: FinanceCase, rate=0.0, params=P) -> tuple[FinanceCase, list[str]]:
    fin = case.inputs.model_copy(
        update={"degradation_by_asset": {} if rate is None else {"bess": rate}}
    )
    return dg.apply(dataclasses.replace(case, inputs=fin), params)


def _capacity(case: FinanceCase) -> list[float]:
    tl = build_timeline(case)
    op = np.array(tl.years) >= 2031
    return list(dg.capacity_by_year(case, tl, "bess")[op])


def _fade() -> float:
    return P.calendar_fade + dg.cycle_fade(P, CYCLING.cycle_counts)


def test_each_year_is_the_mean_of_its_start_and_end_and_new_cells_are_full_again():
    case, flags = _applied(_case(CYCLING))
    f = _fade()
    # The cycling life is 8 years: 2031-2038 on the first cells, 2039-2042 on the second.
    by_hand = [1.0 - f * (k + 0.5) for k in range(8)] + [
        1.0 - f * (k + 0.5) for k in range(4)
    ]
    assert _capacity(case) == pytest.approx(by_hand, rel=1e-12)
    # A stated 0 does not switch the curve off; the reader is told.
    assert "battery_fade_curve_over_zero:bess" in flags
    unstated, flags = _applied(_case(CYCLING), None)
    assert _capacity(unstated) == pytest.approx(by_hand, rel=1e-12)
    assert "battery_fade_curve_over_zero:bess" not in flags


def test_cells_nobody_buys_again_go_on_fading_to_nothing():
    case, _ = _applied(_case(CYCLING, rule="fixed"))
    f = _fade()
    got = _capacity(case)
    assert got == pytest.approx(
        [max(0.0, 1.0 - f * (k + 0.5)) for k in range(12)], rel=1e-12
    )
    assert got[8] < got[7]
    # So a life longer than the horizon ends at 0, never below it.
    steep = dataclasses.replace(P, calendar_fade=0.3, eol_fade=0.9)
    worn, _ = _applied(_case(CYCLING, rule="fixed"), params=steep)
    assert _capacity(worn)[-1] == 0.0


def test_a_stated_rate_replaces_the_curve_and_starts_again_with_new_cells():
    case, _ = _applied(_case(CYCLING), 0.02)
    assert _capacity(case) == pytest.approx(
        [0.98**k for k in range(8)] + [0.98**k for k in range(4)]
    )
    fixed, _ = _applied(_case(CYCLING, rule="fixed"), 0.02)
    assert _capacity(fixed) == pytest.approx([0.98**k for k in range(12)])


def test_a_list_of_zeros_says_that_no_capacity_is_lost():
    case, flags = _applied(_case(CYCLING), [0.0])
    assert _capacity(case) == [1.0] * 12
    assert "battery_fade_curve_over_zero:bess" not in flags


def _with_export(case: FinanceCase) -> FinanceCase:
    t = case.templates[0]
    line = TemplateLine(
        "x:battery:bess",
        "energy_export",
        1_000.0,
        "export",
        degrades_with="bess",
        source="export_price",
    )
    return dataclasses.replace(
        case, templates=(dataclasses.replace(t, lines=(*t.lines, line)),)
    )


def test_the_cash_line_and_the_storage_cost_read_the_same_capacity():
    case, _ = _applied(_with_export(_case(CYCLING)))
    r = run_case(case)
    op = np.array(r.tl.years) >= 2031
    left = _capacity(case)
    assert list(r.op.lines["x:battery:bess"][op]) == pytest.approx(
        [1_000.0 * c for c in left]
    )
    d = 1.07 ** -(np.array(r.tl.years)[op] - 2030.0)
    assert r.lcos["assets"]["bess"]["pv_discharge_mwh"] == pytest.approx(
        float((1_000.0 * np.array(left) * d).sum()), rel=1e-9
    )


def test_a_storage_with_no_rate_and_no_curve_does_not_fade():
    # No cycles counted (no solved state of charge): nothing says how fast it wears.
    case, _ = _applied(
        _with_export(_case(StorageYear(1_000.0, 1_100.0, 0.0, 0.0))), None
    )
    r = run_case(case)
    op = np.array(r.tl.years) >= 2031
    assert list(r.op.lines["x:battery:bess"][op]) == [1_000.0] * 12


# ── the storage's part of the owner's lines ─────────────────────────────────


def _lines():
    return [
        TemplateLine(
            "export_price:export_price:pv",
            "energy_export",
            700.0,
            "export",
            degrades_with="pv",
            source="export_price",
        ),
        TemplateLine(
            "bill:item:feed",
            "energy_export",
            300.0,
            "export",
            source="bill",
            tariff_item="feed",
        ),
        TemplateLine("bill:energy", "energy_import", -500.0, "tariff", source="bill"),
        TemplateLine(
            "asset:opex:StorageUnit:bess", "vom", -40.0, "opex", source="asset"
        ),
        TemplateLine("fom:bess", "fom", -20.0, "opex", source="asset"),
    ]


def _split(sy: StorageYear, lines=None, **over):
    from services.results.finance_case import _battery_fade_lines

    flags: list[str] = []
    kw = {
        "shared": False,
        "own": True,
        "bought": {"bill:energy"},
        "avoided": False,
        "fees": set(),
        **over,
    }
    got = _battery_fade_lines(lines or _lines(), {"bess": sy}, flags=flags, **kw)
    return {ln.key: ln for ln in got}, flags


SY = StorageYear(
    100.0,
    110.0,
    60.0,
    0.0,
    om_keys=("asset:opex:StorageUnit:bess", "fom:bess"),
    export_value=200.0,
    exported_share=0.5,
)


def test_an_owner_without_the_export_and_the_bill_has_nothing_split():
    got, flags = _split(SY, own=False)
    assert flags == [] and set(got) == {ln.key for ln in _lines()}
    # Its variable cost does not fade either: the income is not there.
    assert got["asset:opex:StorageUnit:bess"].fading_share == 0.0


def test_two_batteries_share_the_bought_energy_and_a_wholesale_line_carries_its_part():
    from services.results.finance_case import _battery_fade_lines

    lines = [
        *_lines(),
        TemplateLine(
            "import_price", "energy_wholesale", -100.0, "export", source="import_price"
        ),
    ]
    small = dataclasses.replace(
        SY, export_value=100.0, charge_import_cost=12.0, exported_share=1.0
    )
    got = {
        ln.key: ln.amount
        for ln in _battery_fade_lines(
            lines,
            {"bess": SY, "small": small},
            shared=False,
            own=True,
            bought={"bill:energy", "import_price"},
            avoided=False,
            fees=set(),
            flags=[],
        )
    }
    # 30 and 12 of the 600 bought: 5 % and 2 % of each line.
    assert got["bill:energy:battery:bess"] == pytest.approx(-25.0)
    assert got["import_price:battery:bess"] == pytest.approx(-5.0)
    assert got["import_price:battery:small"] == pytest.approx(-2.0)
    assert got["import_price"] == pytest.approx(-93.0) and got[
        "bill:energy"
    ] == pytest.approx(-465.0)


def test_the_storage_part_of_every_export_line_fades_and_year_one_is_unchanged():
    got, flags = _split(SY)
    # 200 of the 1,000 is the storage's: a fifth of each line.
    pv = "export_price:export_price:pv"
    assert got[pv].amount == pytest.approx(560.0) and got[pv].degrades_with == "pv"
    assert got[f"{pv}:battery:bess"].amount == pytest.approx(140.0)
    assert got["bill:item:feed"].amount == pytest.approx(240.0)
    assert got["bill:item:feed"].degrades_with is None
    feed = got["bill:item:feed:battery:bess"]
    assert (feed.amount, feed.degrades_with, feed.tariff_item) == (
        pytest.approx(60.0),
        "bess",
        "feed",
    )
    # Charging: half its discharge is exported, so half its import cost follows the capacity.
    energy = got["bill:energy:battery:bess"]
    assert (energy.amount, energy.degrades_with, energy.part_of) == (
        pytest.approx(-30.0),
        "bess",
        "bill:energy",
    )
    assert got["bill:energy"].amount == pytest.approx(-470.0)
    # The variable cost: 40, of which the exported half follows the capacity. One cost, in one line:
    # at 60 % of the capacity, 40 x (0.5 x 0.6 + 0.5) = 32.
    om = got["asset:opex:StorageUnit:bess"]
    assert (om.amount, om.degrades_with, om.fading_share) == (-40.0, "bess", 0.5)
    assert om.amount * om.faded(0.6) == pytest.approx(-32.0)
    # The fixed cost and the bill do not.
    assert (
        got["fom:bess"].degrades_with is None
        and got["bill:energy"].degrades_with is None
    )
    assert sum(ln.amount for ln in got.values()) == pytest.approx(
        sum(ln.amount for ln in _lines())
    )
    assert flags == []


def test_a_storage_that_lowers_the_export_revenue_keeps_its_sign():
    got, _ = _split(dataclasses.replace(SY, export_value=-250.0))
    assert got["bill:item:feed"].amount == pytest.approx(375.0)
    assert got["bill:item:feed:battery:bess"].amount == pytest.approx(-75.0)


@pytest.mark.parametrize("value", [-250.0, 200.0])
@pytest.mark.parametrize("compared", [False, True])
def test_the_split_of_the_export_line_adds_no_cost_and_no_revenue(value, compared):
    """The battery's part of the export is negative where it charges from what the site would have
    sold. That is less income, not a cost: without a fade the split changes no figure."""

    def result(lines):
        case = _with_om(*lines)
        rates = {"pv": 0.0, "bess": [0.0]}
        case = dataclasses.replace(
            case, inputs=case.inputs.model_copy(update={"degradation_by_asset": rates})
        )
        if (
            compared
        ):  # today's site exports as well: a line both have is no cost of the project
            t = case.templates[0]
            case = dataclasses.replace(
                case, counterfactual=(dataclasses.replace(t, lines=(export,)),)
            )
        return run_case(case, layers=LAYER)

    export = TemplateLine(
        "sale", "energy_export", 1_000.0, "export", source="export_price"
    )
    got, _ = _split(dataclasses.replace(SY, export_value=value), [export])
    whole, split = result([export]), result([got["sale"], got["sale:battery:bess"]])
    for name in ("lcoe_nominal_per_mwh", "project_pre_tax_npv"):
        assert whole.metrics[name] is not None
        assert split.metrics[name] == pytest.approx(whole.metrics[name])
    assert list(split.op.revenue) == pytest.approx(list(whole.op.revenue))
    assert list(split.op.costs) == pytest.approx(list(whole.op.costs))


@pytest.mark.parametrize(
    "sy, over",
    [(SY, {"shared": True}), (dataclasses.replace(SY, export_value=None), {})],
)
def test_an_export_part_that_is_not_known_is_not_faded_and_says_so(sy, over):
    got, flags = _split(sy, **over)
    assert got["export_price:export_price:pv"].amount == 700.0
    assert not any(":battery:" in key for key in got)
    assert flags == ["battery_fade_export_not_established:bess"]
    # A cost fades only as far as the income it earns: here not at all.
    assert "bill:energy:battery:bess" not in got
    assert got["asset:opex:StorageUnit:bess"].fading_share == 0.0


def test_only_what_the_split_can_know_is_split():
    export, feed, bill, om, fom = _lines()
    # One export line without a figure: which part of the rest is the storage's is not known.
    got, flags = _split(SY, [export, dataclasses.replace(feed, amount=None), om])
    assert (
        set(got) == {export.key, feed.key, om.key} and got[om.key].fading_share == 0.0
    )
    assert flags == ["battery_fade_export_not_established:bess"]
    # No export at all, an export of nothing, a storage that adds nothing: no split and no warning.
    for sy, lines in (
        (dataclasses.replace(SY, export_value=None), [bill, om]),
        (SY, [dataclasses.replace(export, amount=0.0), om]),
        (dataclasses.replace(SY, export_value=0.0), [export, om]),
    ):
        got, flags = _split(sy, lines)
        assert not any(":battery:" in key for key in got) and flags == []
    # A contract's income is not the export price's, and another asset's cost is not the storage's.
    sale = TemplateLine(
        "contract:ppa", "energy_export", 400.0, "export", source="contract"
    )
    other = dataclasses.replace(om, key="asset:opex:Generator:chp")
    got, _ = _split(SY, [export, sale, om, other])
    assert got["contract:ppa"] == sale and got[other.key] == other
    # Nothing bought to charge: no line of 0.
    got, _ = _split(dataclasses.replace(SY, charge_import_cost=0.0))
    assert "bill:energy:battery:bess" not in got


@pytest.mark.parametrize(
    "discharge, share, told",
    [(100.0, 0.5, True), (100.0, 1.0, False), (0.0, 0.0, False)],
)
def test_what_a_battery_saves_on_the_bill_is_named_only_where_it_saves(
    discharge, share, told
):
    sy = dataclasses.replace(SY, discharge_mwh=discharge, exported_share=share)
    assert ("battery_fade_bill_not_faded:bess" in _split(sy, avoided=True)[1]) is told
    assert "battery_fade_bill_not_faded:bess" not in _split(sy, avoided=False)[1]


def test_a_storage_without_an_export_part_keeps_the_hash_of_its_case():
    from services.results.finance_case import _canon

    assert not {"export_value", "exported_share"} & set(
        _canon(StorageYear(1.0, 1.0, 0.0, 0.0))
    )
    for over in ({"export_value": 5.0}, {"exported_share": 0.5}):
        assert {"export_value", "exported_share"} <= set(
            _canon(StorageYear(1.0, 1.0, 0.0, 0.0, **over))
        )
    line = _lines()[0]
    assert not {"fading_share", "part_of"} & set(_canon(line))
    assert _canon(dataclasses.replace(line, part_of="x"))["part_of"] == "x"


def test_a_battery_that_only_exports_fades_its_variable_cost_in_full():
    got, _ = _split(dataclasses.replace(SY, exported_share=1.0))
    om = got["asset:opex:StorageUnit:bess"]
    assert (om.degrades_with, om.fading_share, om.faded(0.6)) == (
        "bess",
        1.0,
        pytest.approx(0.6),
    )


def _with_om(*lines) -> FinanceCase:
    """The cycling battery with a variable cost of 40,000 a year, written as `lines`."""
    sy = dataclasses.replace(CYCLING, om_keys=(lines[0].key,))
    case = _with_export(_case(sy))
    t = case.templates[0]
    t = dataclasses.replace(
        t, lines=(*t.lines, *lines), energy_mwh={**t.energy_mwh, "pv": 2_000.0}
    )
    case, _ = _applied(dataclasses.replace(case, templates=(t,)))
    rates = {**case.inputs.degradation_by_asset, "pv": 0.0}
    return dataclasses.replace(
        case, inputs=case.inputs.model_copy(update={"degradation_by_asset": rates})
    )


@pytest.mark.parametrize("held", [False, True])
def test_grid_charging_that_fades_lowers_the_cost_in_the_lcoe(held):
    """500 bought, 300 of it to charge a battery that exports all it gives."""
    bill = TemplateLine(
        "bill:energy", "energy_import", -500_000.0, "tariff", source="bill"
    )
    export = TemplateLine(
        "sale", "energy_export", 1_000_000.0, "export", source="export_price"
    )
    sy = dataclasses.replace(
        SY, charge_import_cost=300_000.0, exported_share=1.0, export_value=1_000.0
    )
    got, _ = _split(sy, [export, bill])
    case = _with_om(*got.values())
    if held:  # today's site buys too: a saving, not a cost
        t = case.templates[0]
        case = dataclasses.replace(
            case, counterfactual=(dataclasses.replace(t, lines=(bill,)),)
        )
    from services.finance.engine import _asset_costs

    left = np.array(_capacity(case))
    r = run_case(case, layers=LAYER)
    for i, year in enumerate((2031, 2032, 2033)):
        cost = 0.0 if held else 200_000.0 + 300_000.0 * left[i]
        assert _asset_costs(r.op, case)[r.tl.index(year)] - 1_000.0 == pytest.approx(
            cost
        )
    assert left[2] < 0.99


def test_a_fade_reaches_a_line_priced_by_the_year_and_one_with_two_legs():
    years = tuple((y, 100.0 + y - 2030) for y in range(2030, 2060))
    by_year = TemplateLine(
        "by_year",
        "energy_export",
        100.0,
        "export",
        degrades_with="bess",
        amount_by_year=years,
    )
    legs = TemplateLine(
        "legs",
        "ppa_settlement",
        60.0,
        "contract",
        degrades_with="bess",
        price=50.0,
        price_qty_mwh=2.0,
        indexation=0.0,
    )
    case = _with_om(by_year, legs)
    left, op = np.array(_capacity(case)), run_case(case, layers=LAYER).op
    first = op.tl.index(2031)
    for i in (0, 2, 4):
        assert op.lines["by_year"][first + i] == pytest.approx((101.0 + i) * left[i])
        assert op.lines["legs"][first + i] == pytest.approx(60.0 * left[i])
        assert op.legs["legs"][0][first + i] == pytest.approx(100.0 * left[i])


def test_a_line_with_an_unknown_part_is_unknown():
    from services.finance.cashflow import whole_lines

    a = np.array([1.0, 2.0])
    meta = {
        key: TemplateLine(key, "vom", 1.0, "opex", part_of=of)
        for key, of in (
            ("x", None),
            ("x:part", "x"),
            ("y", None),
            ("y:part", "y"),
            ("z", None),
        )
    }
    got = whole_lines({"x": a, "x:part": None, "y": None, "y:part": a, "z": a}, meta)
    assert got["x"] is None and got["y"] is None and list(got["z"]) == [1.0, 2.0]
    assert list(whole_lines({"x": a, "x:part": -a}, meta)["x"]) == [0.0, 0.0]


@pytest.mark.live_solve
def test_surplus_charged_for_the_sites_own_use_does_not_fade(reset_backend):
    """The battery stores panel output at midday and serves the site with it: it lowers the export
    revenue, and earns on the bill, which does not fade. So the lost revenue does not fade either,
    or a worn battery would be worth more than a new one."""
    from tests import test_finance_case_adapter as F

    got = {}

    n, com = F._hourly_year()
    n, cfg = F._solve(n, com)
    for name, loss in (("wears", {"pv": 0.0}), ("new", {"pv": 0.0, "bess": [0.0]})):
        got[name] = run_case(F._case(n, cfg, F._fin(degradation_by_asset=loss)))
    storage = got["wears"].case.templates[0].storage["bess"]
    assert storage.charge_surplus_cost > 0 and storage.exported_share < 0.01
    assert (
        got["wears"].metrics["project_pre_tax_npv"]
        <= got["new"].metrics["project_pre_tax_npv"] + 0.01
    )


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "panels, evening_price, load, evening_load, bought, surplus, sold",
    [
        (0.001, 150.0, 0.0, 0.0, True, False, "all"),
        (2.0, 150.0, 0.0, 0.0, False, True, "all"),
        (0.5, 150.0, 0.0, 0.0, True, True, "all"),
        (0.5, 150.0, 0.0, 0.2, True, True, "part"),
        (2.0, 150.0, 0.0, 0.2, False, True, "part"),
        (0.001, 10.0, 1.0, 1.0, True, False, "none"),
        (2.0, 10.0, 0.0, 1.0, False, True, "none"),
        (2.0, 10.0, 1.0, 1.0, True, True, "none"),
    ],
)
def test_a_battery_that_wears_is_never_worth_more_than_one_that_does_not(
    reset_backend, panels, evening_price, load, evening_load, bought, surplus, sold
):
    """Whatever it charges from (bought energy, surplus, both) and whoever uses it."""
    from tests import test_finance_case_storage_and_meters as M

    n = M._site()
    n.generators.loc["pv", "p_nom"] = panels
    evening = np.isin(np.arange(24), [18, 19, 20])
    n.loads_t["p_set"] = pd.DataFrame(
        {"load": np.where(evening, evening_load, load)}, index=n.snapshots
    )
    price = np.where(evening, evening_price, 10.0)
    n.links_t["ic_export_price"] = pd.DataFrame({"export": price}, index=n.snapshots)
    n, cfg = M._solve(n, M._commercial(M._single_owner(n)))
    got = {}
    for name, loss in (("wears", {"pv": 0.0}), ("new", {"pv": 0.0, "bess": [0.0]})):
        got[name] = run_case(M._build(n, cfg, M._fin(degradation_by_asset=loss)))
    storage = got["wears"].case.templates[0].storage["bess"]
    # The site is the one the case is named for (a trace of the smallest panel aside).
    assert storage.discharge_mwh > 100.0
    assert (storage.charge_import_cost > 100.0) == bought
    assert (storage.charge_surplus_cost > 100.0) == surplus
    share = storage.exported_share
    kind = "none" if share < 0.001 else "all" if share > 0.999 else "part"
    assert kind == sold
    worn, unworn = (got[k].metrics["project_pre_tax_npv"] for k in ("wears", "new"))
    if sold == "none":
        assert worn == pytest.approx(unworn)
    else:
        assert worn < unworn - 100.0


@pytest.mark.live_solve
def test_the_charging_cost_comes_off_the_bill_and_the_grid_energy(reset_backend):
    """The battery charges at night at a tariff of 60 and an energy price of 20 a MWh."""
    from tests import test_finance_case_storage_and_meters as M

    n = M._site()
    price = np.where(np.isin(np.arange(24), [18, 19, 20]), 400.0, 10.0)
    n.links_t["ic_export_price"] = pd.DataFrame({"export": price}, index=n.snapshots)
    n, cfg = M._solve(n, M._commercial(M._single_owner(n)))
    t = M._build(n, cfg).templates[0]
    sy = t.storage["bess"]
    assert sy.charge_import_cost > 0 and sy.exported_share > 0
    # By hand: what it sells, less the midday surplus it stores, as far as that is sold again.
    hour, w = np.arange(24), n.snapshot_weightings.objective.to_numpy(float)
    out = n.links_t.p0["export"].to_numpy(float)
    charge, discharge = (
        n.storage_units_t[k]["bess"].to_numpy(float) for k in ("p_store", "p_dispatch")
    )
    evening, midday = np.isin(hour, [18, 19, 20]), (hour >= 10) & (hour < 14)
    sold = np.where(evening, np.minimum(out, discharge), 0.0)
    share = float((w * sold).sum() / (w * discharge).sum())
    stored = float((w * charge)[midday].sum()) * 10.0
    assert 0.0 < share < 1.0 and stored > 0.0
    assert sy.exported_share == pytest.approx(share)
    assert sy.export_value == pytest.approx(
        float((w * sold).sum()) * 400.0 - share * stored
    )
    parts = {
        ln.part_of: ln.amount
        for ln in t.lines
        if ":battery:" in ln.key and ln.stream != "energy_export"
    }
    assert len(parts) == 2
    assert sum(parts.values()) == pytest.approx(
        -sy.charge_import_cost * sy.exported_share
    )
    whole = {
        key: sum(ln.amount for ln in t.lines if key in (ln.key, ln.part_of))
        for key in parts
    }
    # Each line gives up the same share of itself.
    shares = [parts[key] / whole[key] for key in parts]
    assert 0.0 < shares[0] < 1.0 and shares[0] == pytest.approx(shares[1])
    assert {ln.source for ln in t.lines if ln.key in parts} == {"bill", "asset"}


@pytest.mark.live_solve
def test_an_owner_who_gets_no_battery_export_keeps_its_own_revenue(reset_backend):
    """The developer owns the plant, the site gets the battery's export and pays the bill."""
    from tests import test_finance_case_storage_and_meters as M

    n = M._site()
    price = np.where(np.isin(np.arange(24), [18, 19, 20]), 400.0, 10.0)
    n.links_t["ic_export_price"] = pd.DataFrame({"export": price}, index=n.snapshots)
    vf = {
        "template": "custom",
        "participants": [
            {"id": "site", "name": "Site", "role": "offtaker"},
            {"id": "developer", "name": "Developer", "role": "developer"},
        ],
        "asset_owners": [
            {"asset_id": "pv", "component": "Generator", "owner": "developer"},
            {"asset_id": "bess", "component": "StorageUnit", "owner": "developer"},
        ],
        "export_revenue_to": "asset_owner",
    }
    n, cfg = M._solve(n, M._commercial(vf))

    def revenue(loss):
        from routers.results import _result_df
        from services.results.finance_case import build_finance_case

        fin = M._fin(degradation_by_asset={"pv": 0.0, "bess": loss})
        case = build_finance_case(n, cfg, fin, result_df=_result_df, owner="developer")
        assert not any(":battery:" in ln.key for ln in case.templates[0].lines)
        op = run_case(case).op
        return sum(
            v
            for key, v in op.lines.items()
            if op.line_meta[key].stream == "energy_export"
        )

    whole = revenue([0.0])
    assert max(whole) > 0 and list(revenue(0.0)) == pytest.approx(list(whole))


def test_the_lcoe_counts_a_partly_fading_cost_once():
    vom = TemplateLine(
        "om",
        "vom",
        -40_000.0,
        "opex",
        degrades_with="bess",
        source="asset",
        fading_share=0.5,
    )
    half = dataclasses.replace(vom, amount=-20_000.0, fading_share=1.0)
    one, two = (
        _with_om(vom),
        _with_om(half, dataclasses.replace(half, key="rest", degrades_with=None)),
    )
    left = np.array(_capacity(one))
    assert 0.0 < left.min() < 0.95
    a, b = run_case(one, layers=LAYER), run_case(two, layers=LAYER)
    op = np.array(a.tl.years) >= 2031
    assert list(a.op.lines["om"][op]) == pytest.approx(
        list(-40_000.0 * (0.5 * left + 0.5))
    )
    assert list(a.op.lines["om"]) == pytest.approx(
        list(b.op.lines["om"] + b.op.lines["rest"])
    )
    assert a.metrics["lcoe_nominal_per_mwh"] is not None
    for key in ("lcoe_nominal_per_mwh", "project_pre_tax_npv"):
        assert a.metrics[key] == pytest.approx(b.metrics[key])
    # Written as one half that fades in full and one given back, the LCOE counted 60, not 40.
    from services.finance.engine import _asset_costs

    year = a.tl.index(2032)
    assert _asset_costs(a.op, one)[year] == pytest.approx(
        1_000.0 + 40_000.0 * (0.5 * left[1] + 0.5)
    )
    # The storage cost divides by the whole discharge, which fades in full: so does the cost in it.
    full = run_case(_with_om(dataclasses.replace(vom, fading_share=1.0)), layers=LAYER)
    none = run_case(_with_om(dataclasses.replace(vom, fading_share=0.0)), layers=LAYER)
    assert a.lcos["assets"]["bess"]["pv_om"] == pytest.approx(
        full.lcos["assets"]["bess"]["pv_om"]
    )
    assert none.lcos["assets"]["bess"]["pv_om"] == pytest.approx(
        full.lcos["assets"]["bess"]["pv_om"]
    )


# ── the export without the storage ──────────────────────────────────────────


def _site(export, imports, limit=10.0):
    from models.commercial import CommercialConfig

    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(len(export)))
    n.add("Bus", ["grid", "site"])
    n.add("Link", "out", bus0="site", bus1="grid", p_nom=limit)
    n.add("Link", "in", bus0="grid", bus1="site", p_nom=limit)
    n.links["p_nom_opt"] = limit
    n.links_t.p0 = pd.DataFrame(
        {"out": export, "in": imports}, index=n.snapshots, dtype=float
    )
    return n, CommercialConfig(poc_link="in", export_link="out")


def test_the_export_without_the_storage_nets_its_import_and_keeps_the_connection_limit():
    from services.results.finance_case import _export_without

    # Hour 1: discharges 4 of an export of 9. Hour 2: charges 3 from the plant, 5 still leave.
    # Hour 3: charges 6 with the connection full: only its 10 could have left.
    # Hour 4: charges 5, 2 of it bought: the 3 of the plant would have left.
    # Hour 5: discharges 4, 1 into the site's load: the site would have imported it.
    n, parsed = _site([9.0, 5.0, 10.0, 0.0, 3.0], [0.0, 0.0, 0.0, 2.0, 0.0])
    ch, di = np.array([0.0, 3.0, 6.0, 5.0, 0.0]), np.array([4.0, 0.0, 0.0, 0.0, 4.0])
    export, without = _export_without(n, parsed, ch, di, n.links_t.p0["in"].to_numpy())
    assert list(export) == [9.0, 5.0, 10.0, 0.0, 3.0]
    assert list(without) == [5.0, 8.0, 10.0, 3.0, 0.0]
    # The limit is the size the solve built at its availability, else the size typed.
    n.links_t.p_max_pu["out"] = [0.6] * 5
    assert list(
        _export_without(n, parsed, ch, di, n.links_t.p0["in"].to_numpy())[1]
    ) == [5.0, 6.0, 6.0, 3.0, 0.0]
    n.links["p_nom_opt"] = 5.0
    assert (
        max(_export_without(n, parsed, ch, di, n.links_t.p0["in"].to_numpy())[1]) == 3.0
    )
    n.links = n.links.drop(columns="p_nom_opt")
    assert (
        max(_export_without(n, parsed, ch, di, n.links_t.p0["in"].to_numpy())[1]) == 6.0
    )
    # An hour without a figure on either side leaves the whole split unknown.
    gap = np.array([np.nan, 0.0, 0.0, 0.0, 0.0])
    assert _export_without(n, parsed, gap, di, n.links_t.p0["in"].to_numpy()) is None
    n.links_t.p0 = n.links_t.p0.drop(columns="out")
    assert _export_without(n, parsed, ch, di, np.zeros(5)) is None


# ── around it ───────────────────────────────────────────────────────────────


def test_a_sensitivity_step_leaves_a_battery_on_its_curve():
    from services.finance.sensitivity import StepRefused, degradation_step

    rates = {"pv": 0.005, "bess": 0.0, "list": [0.0]}
    got, _ = degradation_step(
        {"degradation_by_asset": rates}, 0.0025, storages={"bess", "list"}
    )
    assert got["degradation_by_asset"] == {"pv": 0.0075, "bess": 0.0, "list": [0.0025]}
    with pytest.raises(StepRefused):
        degradation_step(
            {"degradation_by_asset": {"bess": 0.0}}, 0.0025, storages={"bess"}
        )


def test_a_case_with_a_battery_that_cycles_reads_out_of_date_once():
    from services.finance.investment_case_runner import case_rules

    assert case_rules({}, degradation="curve") == {"battery_fade": 1}
    assert case_rules({}) == {}
