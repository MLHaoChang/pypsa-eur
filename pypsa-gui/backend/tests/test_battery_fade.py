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


def _applied(case: FinanceCase, rate=0.0, params=P) -> tuple[FinanceCase, list[str]]:
    fin = case.inputs.model_copy(update={"degradation_by_asset": {} if rate is None else {"bess": rate}})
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
    by_hand = [1.0 - f * (k + 0.5) for k in range(8)] + [1.0 - f * (k + 0.5) for k in range(4)]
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
    assert got == pytest.approx([max(0.0, 1.0 - f * (k + 0.5)) for k in range(12)], rel=1e-12)
    assert got[8] < got[7]
    # So a life longer than the horizon ends at 0, never below it.
    steep = dataclasses.replace(P, calendar_fade=0.3, eol_fade=0.9)
    worn, _ = _applied(_case(CYCLING, rule="fixed"), params=steep)
    assert _capacity(worn)[-1] == 0.0


def test_a_stated_rate_replaces_the_curve_and_starts_again_with_new_cells():
    case, _ = _applied(_case(CYCLING), 0.02)
    assert _capacity(case) == pytest.approx([0.98**k for k in range(8)] + [0.98**k for k in range(4)])
    fixed, _ = _applied(_case(CYCLING, rule="fixed"), 0.02)
    assert _capacity(fixed) == pytest.approx([0.98**k for k in range(12)])


def test_a_list_of_zeros_says_that_no_capacity_is_lost():
    case, flags = _applied(_case(CYCLING), [0.0])
    assert _capacity(case) == [1.0] * 12
    assert "battery_fade_curve_over_zero:bess" not in flags


def _with_export(case: FinanceCase) -> FinanceCase:
    t = case.templates[0]
    line = TemplateLine("x:battery:bess", "energy_export", 1_000.0, "export", degrades_with="bess",
                        source="export_price")
    return dataclasses.replace(case, templates=(dataclasses.replace(t, lines=(*t.lines, line)),))


def test_the_cash_line_and_the_storage_cost_read_the_same_capacity():
    case, _ = _applied(_with_export(_case(CYCLING)))
    r = run_case(case)
    op = np.array(r.tl.years) >= 2031
    left = _capacity(case)
    assert list(r.op.lines["x:battery:bess"][op]) == pytest.approx([1_000.0 * c for c in left])
    d = 1.07 ** -(np.array(r.tl.years)[op] - 2030.0)
    assert r.lcos["assets"]["bess"]["pv_discharge_mwh"] == pytest.approx(
        float((1_000.0 * np.array(left) * d).sum()), rel=1e-9)


def test_a_storage_with_no_rate_and_no_curve_does_not_fade():
    # No cycles counted (no solved state of charge): nothing says how fast it wears.
    case, _ = _applied(_with_export(_case(StorageYear(1_000.0, 1_100.0, 0.0, 0.0))), None)
    r = run_case(case)
    op = np.array(r.tl.years) >= 2031
    assert list(r.op.lines["x:battery:bess"][op]) == [1_000.0] * 12


# ── the storage's part of the owner's lines ─────────────────────────────────


def _lines():
    return [
        TemplateLine("export_price:export_price:pv", "energy_export", 700.0, "export",
                     degrades_with="pv", source="export_price"),
        TemplateLine("bill:item:feed", "energy_export", 300.0, "export", source="bill", tariff_item="feed"),
        TemplateLine("bill:energy", "energy_import", -500.0, "tariff", source="bill"),
        TemplateLine("asset:opex:StorageUnit:bess", "vom", -40.0, "opex", source="asset"),
        TemplateLine("fom:bess", "fom", -20.0, "opex", source="asset"),
    ]


def _split(sy: StorageYear, lines=None, **over):
    from services.results.finance_case import _battery_fade_lines

    flags: list[str] = []
    kw = {"shared": False, "avoided": False, "fees": set(), "k": "_", "base_year": 2030, **over}
    got = _battery_fade_lines(lines or _lines(), {"bess": sy}, flags=flags, **kw)
    return {ln.key: ln for ln in got}, flags


SY = StorageYear(100.0, 110.0, 60.0, 0.0, om_keys=("asset:opex:StorageUnit:bess", "fom:bess"),
                 export_value=200.0, exported_share=0.5)


def test_the_storage_part_of_every_export_line_fades_and_year_one_is_unchanged():
    got, flags = _split(SY)
    # 200 of the 1,000 is the storage's: a fifth of each line.
    pv = "export_price:export_price:pv"
    assert got[pv].amount == pytest.approx(560.0) and got[pv].degrades_with == "pv"
    assert got[f"{pv}:battery:bess"].amount == pytest.approx(140.0)
    assert got["bill:item:feed"].amount == pytest.approx(240.0)
    assert got["bill:item:feed"].degrades_with is None
    feed = got["bill:item:feed:battery:bess"]
    assert (feed.amount, feed.degrades_with, feed.tariff_item) == (pytest.approx(60.0), "bess", "feed")
    # Charging: half its discharge is exported, so half its import cost follows the capacity.
    assert got["battery_charging:bess"].amount == pytest.approx(-30.0)
    assert got["battery_charging:bess"].degrades_with == "bess"
    assert got["battery_charging_base:bess"].amount == pytest.approx(30.0)
    assert got["battery_charging_base:bess"].degrades_with is None
    # The variable cost: 40, of which the exported half follows the capacity. The line itself fades
    # in full, as the discharge under the storage cost does; the pair gives the other half back.
    om = got["asset:opex:StorageUnit:bess"]
    kept, base = got["battery_vom:asset:opex:StorageUnit:bess"], got["battery_vom_base:asset:opex:StorageUnit:bess"]
    assert (om.amount, kept.amount, base.amount) == (-40.0, pytest.approx(20.0), pytest.approx(-20.0))
    assert (om.degrades_with, kept.degrades_with, base.degrades_with) == ("bess", "bess", None)
    assert {(ln.stream, ln.esc_class) for ln in (om, kept, base)} == {("vom", "opex")}
    # At 60 % of the capacity: 40 x (0.5 x 0.6 + 0.5) = 32.
    assert 0.6 * (om.amount + kept.amount) + base.amount == pytest.approx(-32.0)
    # The fixed cost and the bill do not.
    assert got["fom:bess"].degrades_with is None and got["bill:energy"].degrades_with is None
    assert sum(ln.amount for ln in got.values()) == pytest.approx(sum(ln.amount for ln in _lines()))
    assert flags == []


def test_a_storage_that_lowers_the_export_revenue_keeps_its_sign():
    got, _ = _split(dataclasses.replace(SY, export_value=-250.0))
    assert got["bill:item:feed"].amount == pytest.approx(375.0)
    assert got["bill:item:feed:battery:bess"].amount == pytest.approx(-75.0)


@pytest.mark.parametrize("sy, over", [(SY, {"shared": True}),
                                      (dataclasses.replace(SY, export_value=None), {})])
def test_an_export_part_that_is_not_known_is_not_faded_and_says_so(sy, over):
    got, flags = _split(sy, **over)
    assert got["export_price:export_price:pv"].amount == 700.0
    assert not any(":battery:" in key for key in got)
    assert flags == ["battery_fade_export_not_established:bess"]
    # A cost fades only as far as the income it earns: here not at all.
    assert not any(key.startswith("battery_charging") for key in got)
    om = [got[k].amount for k in got if k.endswith("asset:opex:StorageUnit:bess") and got[k].degrades_with]
    assert sum(om) == pytest.approx(0.0)
    assert got["battery_vom_base:asset:opex:StorageUnit:bess"].amount == pytest.approx(-40.0)


def test_a_battery_that_only_exports_fades_its_variable_cost_in_full():
    got, _ = _split(dataclasses.replace(SY, exported_share=1.0))
    assert got["asset:opex:StorageUnit:bess"].degrades_with == "bess"
    assert not any(key.startswith("battery_vom") for key in got)


def test_what_is_not_faded_is_flagged():
    assert _split(SY, avoided=True)[1] == ["battery_fade_bill_not_faded:bess"]
    assert _split(dataclasses.replace(SY, exported_share=1.0), avoided=True)[1] == []
    assert _split(SY, fees={"bess"})[1] == ["battery_fade_fee_not_faded:bess"]
    reserve = TemplateLine("reserve", "ancillary", 5.0, "export", source="reserve")
    assert _split(SY, lines=[*_lines(), reserve])[1] == ["battery_fade_fee_not_faded:bess"]


# ── the export without the storage ──────────────────────────────────────────


def _site(export, imports, limit=10.0):
    from models.commercial import CommercialConfig

    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(len(export)))
    n.add("Bus", ["grid", "site"])
    n.add("Link", "out", bus0="site", bus1="grid", p_nom=limit)
    n.add("Link", "in", bus0="grid", bus1="site", p_nom=limit)
    n.links["p_nom_opt"] = limit
    n.links_t.p0 = pd.DataFrame({"out": export, "in": imports}, index=n.snapshots, dtype=float)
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
    n.links_t.p0 = n.links_t.p0.drop(columns="out")
    assert _export_without(n, parsed, ch, di, np.zeros(5)) is None


# ── around it ───────────────────────────────────────────────────────────────


def test_a_sensitivity_step_leaves_a_battery_on_its_curve():
    from services.finance.sensitivity import StepRefused, degradation_step

    rates = {"pv": 0.005, "bess": 0.0, "list": [0.0]}
    got, _ = degradation_step({"degradation_by_asset": rates}, 0.0025, storages={"bess", "list"})
    assert got["degradation_by_asset"] == {"pv": 0.0075, "bess": 0.0, "list": [0.0025]}
    with pytest.raises(StepRefused):
        degradation_step({"degradation_by_asset": {"bess": 0.0}}, 0.0025, storages={"bess"})


def test_a_case_with_a_battery_that_cycles_reads_out_of_date_once():
    from services.finance.investment_case_runner import case_rules

    assert case_rules({}, degradation="curve") == {"battery_fade": 1}
    assert case_rules({}) == {}
