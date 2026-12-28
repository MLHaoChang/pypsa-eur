# SPDX-License-Identifier: MIT
"""A battery's earnings follow the capacity it has left (E5-23), each figure by hand."""

from __future__ import annotations

import copy
import dataclasses

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.finance import degradation as dg
from services.finance.case import (
    BatteryPart,
    FinanceCase,
    StorageYear,
    TemplateLine,
)
from services.finance.engine import run_case
from services.finance.timeline import build_timeline
from tests.test_bess_degradation import CYCLING, P, _case
from tests import test_finance_case_storage_and_meters as M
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
        "x",
        "energy_export",
        1_000.0,
        "export",
        source="export_price",
        battery=(BatteryPart("bess", 1_000.0),),
    )
    return dataclasses.replace(
        case, templates=(dataclasses.replace(t, lines=(*t.lines, line)),)
    )


def test_the_cash_line_and_the_storage_cost_read_the_same_capacity():
    case, _ = _applied(_with_export(_case(CYCLING)))
    r = run_case(case)
    op = np.array(r.tl.years) >= 2031
    left = _capacity(case)
    assert list(r.op.lines["x"][op]) == pytest.approx([1_000.0 * c for c in left])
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
    assert list(r.op.lines["x"][op]) == [1_000.0] * 12


# ── the battery's part of a line, year by year ─────────────────────────────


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


def test_only_the_batterys_part_of_a_line_fades():
    bill = TemplateLine(
        "bill:energy",
        "energy_import",
        -500_000.0,
        "tariff",
        source="bill",
        battery=(BatteryPart("bess", 200_000.0),),
    )
    # A charge the battery avoids in full: nothing now, 90,000 without it.
    demand = TemplateLine(
        "bill:demand",
        "energy_import",
        0.0,
        "tariff",
        source="bill",
        battery=(BatteryPart("bess", 90_000.0),),
    )
    case = _with_om(bill, demand)
    left, op = np.array(_capacity(case)), run_case(case, layers=LAYER).op
    first = op.tl.index(2031)
    for i in (0, 3, 6):
        assert op.lines["bill:energy"][first + i] == pytest.approx(
            -500_000.0 - 200_000.0 * (1.0 - left[i])
        )
        assert op.lines["bill:demand"][first + i] == pytest.approx(
            -90_000.0 * (1.0 - left[i])
        )
    assert left[3] < 0.99


def test_a_part_priced_by_the_year_and_one_with_two_legs_fade_in_their_own_terms():
    years = tuple((y, 100.0 + y - 2030) for y in range(2030, 2060))
    by_year = TemplateLine(
        "by_year",
        "energy_export",
        100.0,
        "export",
        amount_by_year=years,
        battery=(
            BatteryPart(
                "bess", 50.0, amount_by_year=tuple((y, v / 2) for y, v in years)
            ),
        ),
    )
    legs = TemplateLine(
        "legs",
        "ppa_settlement",
        60.0,
        "contract",
        price=50.0,
        price_qty_mwh=2.0,
        indexation=0.0,
        battery=(BatteryPart("bess", 30.0, price_qty_mwh=1.0),),
    )
    case = _with_om(by_year, legs)
    left, op = np.array(_capacity(case)), run_case(case, layers=LAYER).op
    first = op.tl.index(2031)
    for i in (0, 2, 4):
        half = 0.5 + 0.5 * left[i]
        assert op.lines["by_year"][first + i] == pytest.approx((101.0 + i) * half)
        assert op.lines["legs"][first + i] == pytest.approx(60.0 * half)
        assert op.legs["legs"][0][first + i] == pytest.approx(100.0 * half)


def test_a_year_in_which_the_battery_loses_money_does_not_fade_and_is_named():
    """It sells for 105 and pays 95; the energy it buys grows 15 % a year, the price it gets not."""
    sale = TemplateLine(
        "sale",
        "energy_export",
        105_000.0,
        "export",
        source="export_price",
        battery=(BatteryPart("bess", 104_000.0),),
    )
    bill = TemplateLine(
        "bill:energy",
        "energy_import",
        -95_000.0,
        "tariff",
        source="bill",
        battery=(BatteryPart("bess", -95_000.0),),
    )
    case = _with_om(sale, bill)
    # `_with_export` adds a line of 1,000 that is all the battery's: 105 against 95.
    rates = {**case.inputs.escalation, "export": 0.0, "tariff": 0.15}
    case = dataclasses.replace(
        case, inputs=case.inputs.model_copy(update={"escalation": rates})
    )
    op, left = run_case(case, layers=LAYER).op, np.array(_capacity(case))
    first, start = op.tl.index(2031), case.base_year
    brings = [105.0 - 95.0 * 1.15 ** (2031 + i - start) for i in range(12)]
    assert brings[0] > 0 > brings[1]
    lines = lambda i: sum(  # noqa: E731
        op.lines[k][first + i] for k in ("x", "sale", "bill:energy")
    )
    assert lines(0) == pytest.approx(1_000.0 * (1.0 + brings[0] * left[0]))
    for i in (1, 5, 11):
        assert lines(i) == pytest.approx(1_000.0 * (1.0 + brings[i]))
    named = [f for f in op.flags if f.startswith("battery_fade_losing_years:")]
    assert named == [
        "battery_fade_losing_years:" + "+".join(str(y) for y in range(2032, 2043))
    ]


def test_the_storage_cost_fades_its_variable_cost_with_its_discharge():
    """The cash keeps part of it (here: all, in losing years); the levelised cost divides by the
    discharge, which fades, so its cost does too."""

    def om(part):
        ln = TemplateLine(
            "om",
            "vom",
            -40_000.0,
            "opex",
            source="asset",
            battery=(BatteryPart("bess", part),),
        )
        case = _with_om(ln)
        return run_case(case, layers=LAYER), np.array(_capacity(case))

    (whole, left), (none, _) = om(-40_000.0), om(0.0)
    op = np.array(whole.tl.years) >= 2031
    d = 1.07 ** -(np.array(whole.tl.years)[op] - 2030.0)
    grow = 1.0 + whole.case.inputs.escalation["opex"]
    money = 40_000.0 * grow ** (np.array(whole.tl.years)[op] - whole.case.base_year)
    for r in (whole, none):
        assert r.lcos["assets"]["bess"]["pv_om"] == pytest.approx(
            float((money * left * d).sum()), rel=1e-6
        )


def test_the_storage_cost_fades_a_variable_cost_once_that_already_fades_in_the_cash():
    om = TemplateLine(
        "om",
        "vom",
        -40_000.0,
        "opex",
        source="asset",
        battery=(BatteryPart("bess", -40_000.0),),
    )
    sale = TemplateLine(
        "sale",
        "energy_export",
        500_000.0,
        "export",
        battery=(BatteryPart("bess", 500_000.0),),
    )
    case = _with_om(om, sale)
    r, left = run_case(case, layers=LAYER), np.array(_capacity(case))
    op = np.array(r.tl.years) >= 2031
    grow = 1.0 + case.inputs.escalation["opex"]
    faded = 40_000.0 * grow ** (np.array(r.tl.years)[op] - float(case.base_year)) * left
    assert r.op.lines["om"][op] == pytest.approx(-faded)
    d = 1.07 ** -(np.array(r.tl.years)[op] - 2030.0)
    assert r.lcos["assets"]["bess"]["pv_om"] == pytest.approx(
        float((faded * d).sum()), rel=1e-6
    )


def test_a_line_times_a_factor_takes_the_batterys_part_with_it():
    """The volume step of the sensitivity and a part of a year written as a whole one."""
    from services.finance.business_case import _ic_scaled

    ln = TemplateLine(
        "a",
        "ppa_settlement",
        100.0,
        "contract",
        price=10.0,
        price_qty_mwh=8.0,
        amount_by_year=((2031, 100.0),),
        battery=(BatteryPart("bess", 40.0, 3.0, ((2031, 40.0),)),),
    )
    bill = dataclasses.replace(ln, stream="energy_import")
    for got in (ln.scaled(1.5), _ic_scaled(bill, 1.5)):
        assert (got.amount, got.price_qty_mwh) == (150.0, 12.0)
        assert got.battery == (BatteryPart("bess", 60.0, 4.5, ((2031, 60.0),)),)


def test_the_contract_price_that_is_solved_for_scales_the_batterys_part_too():
    from services.finance.engine import _scaled

    plain = TemplateLine(
        "a",
        "ppa_settlement",
        100.0,
        "contract",
        price=10.0,
        battery=(BatteryPart("bess", 40.0),),
    )
    legs = dataclasses.replace(
        plain,
        key="b",
        price_qty_mwh=8.0,
        battery=(BatteryPart("bess", 40.0, price_qty_mwh=3.0),),
    )
    got = _scaled(_with_om(plain, legs), {"a", "b"}, 1.5).templates[0].lines
    a, b = (next(ln for ln in got if ln.key == k) for k in ("a", "b"))
    assert (a.amount, a.battery[0].amount) == (150.0, 60.0)
    # Its price leg only: 8 x 10 and 3 x 10, half as much again.
    assert (b.amount, b.battery[0].amount) == (140.0, 55.0)


def test_a_line_without_a_battery_keeps_the_hash_of_its_case():
    from services.results.finance_case import _canon

    line = TemplateLine("a", "vom", 1.0, "opex")
    assert "battery" not in _canon(line)
    part = dataclasses.replace(line, battery=(BatteryPart("bess", 1.0),))
    assert _canon(part)["battery"][0]["asset"] == "bess"


# ── the difference between two sets of lines ────────────────────────────────


def _line(key, amount, **over):
    return TemplateLine(key, "energy_import", amount, "tariff", source="bill", **over)


def test_each_line_carries_what_the_batteries_add_to_it():
    from services.results.battery_fade import parts

    now = [_line("energy", -300.0), _line("fixed", -50.0), _line("unknown", None)]
    then = [_line("energy", -500.0), _line("fixed", -50.0), _line("demand", -80.0)]
    got = {ln.key: ln for ln in parts(now, then, {"a": 0.75, "b": 0.25, "idle": 0.0})}
    assert [(p.asset, p.amount) for p in got["energy"].battery] == [
        ("a", 150.0),
        ("b", 50.0),
    ]
    assert got["energy"].amount == -300.0  # today's figure stands
    assert got["fixed"].battery == () and got["unknown"].amount is None
    # A charge they avoid in full joins at 0.
    assert got["demand"].amount == 0.0 and got["demand"].battery[0].amount == 60.0
    # Known with them, not known without: named, never guessed.
    assert parts(now, [_line("energy", None)], {"a": 1.0}) == "energy"


# ── the site without its batteries ──────────────────────────────────────────


def _small(imports, export, charge, discharge, *, limits=(10.0, 10.0), price=5.0):
    """(network, config) with these solved flows, MW per hour; the grid supplies at 20."""
    from models.commercial import CommercialConfig

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=len(imports), freq="h"))
    n.add("Bus", ["grid", "site"], carrier="AC")
    n.add("Generator", "supply", bus="grid", p_nom=50.0, marginal_cost=20.0)
    n.add("Link", "in", bus0="grid", bus1="site", p_nom=limits[0])
    n.add("Link", "out", bus0="site", bus1="grid", p_nom=limits[1])
    n.add("StorageUnit", "bess", bus="site", p_nom=5.0, max_hours=2.0)
    n.links["p_nom_opt"] = n.links["p_nom"]

    def frame(**cols):
        return pd.DataFrame(cols, index=n.snapshots, dtype=float)

    n.links_t["p0"] = frame(**{"in": imports, "out": export})
    n.links_t["p1"] = -n.links_t["p0"]
    n.generators_t["p"] = frame(supply=imports)
    n.storage_units_t["p_store"] = frame(bess=charge)
    n.storage_units_t["p_dispatch"] = frame(bess=discharge)
    n.storage_units_t["p"] = frame(bess=np.subtract(discharge, charge))
    n.links_t["ic_energy_price"] = frame(
        **{"out": -np.broadcast_to(price, len(imports))}
    )
    n.meta["ic_links"] = {"priced": ["out"]}
    return n, CommercialConfig(poc_link="in", export_link="out")


def _alone(n, cfg):
    from services.commercial import participants
    from services.results import battery_fade as B

    got = B.without(
        n, cfg, participants.classify_buses(n, cfg), [("StorageUnit", "bess")], B.live
    )
    if isinstance(got, str):
        return got
    p0 = got.frames["links_t", "p0"]
    return got, list(p0["in"]), list(p0["out"])


def test_the_site_without_the_battery_hour_by_hour():
    # 1: gives 4, the site exported 9.        2: stores 3 of the plant's, 5 still leave.
    # 3: stores 5, 2 of it bought.            4: gives 4, 1 of it to the load.
    # 5: gives 2 while 1 is bought and resold: the resale stays, the site buys the 2... of which
    #    1 left the site.                     6: rests, with a resale of 3.
    n, cfg = _small(
        imports=[0, 0, 2, 0, 1, 3],
        export=[9, 5, 0, 3, 2, 3],
        charge=[0, 3, 5, 0, 0, 0],
        discharge=[4, 0, 0, 4, 2, 0],
    )
    got, imp, out = _alone(n, cfg)
    assert imp == [0, 0, 0, 1, 2, 3] and out == [5, 8, 3, 0, 1, 3]
    assert got.stays == {"_": {"bess": 0.0}} and got.share == {"_": {"bess": 1.0}}
    assert got.import_mwh["_"] == 0.0  # 2 less in hour 3, 1 more in hours 4 and 5
    assert list(got.frames["generators_t", "p"]["supply"]) == [0, 0, 0, 1, 2, 3]
    assert (got.frames["storage_units_t", "p_dispatch"]["bess"] == 0.0).all()


@pytest.mark.parametrize(
    "taker", ["supply", "supply beside a sink", "supply behind a line", "sink"]
)
def test_a_grid_supply_that_also_takes_the_export_moves_by_the_net_flow(taker):
    # 1: gives 4, all of it exported.   2: stores 3 of the plant's.   3: stores 2 that are bought.
    n, cfg = _small([0, 0, 2], [9, 5, 0], [0, 3, 2], [4, 0, 0])
    n.links["efficiency"] = 0.5
    n.links_t["p1"] = -n.links_t["p0"] * 0.5
    if taker != "sink":
        n.generators.loc["supply", "p_min_pu"] = -1.0
        n.generators_t["p"]["supply"] = [-4.5, -2.5, 2.0]
    if taker == "supply behind a line":
        n.add("Bus", "far", carrier="AC")
        n.add("Line", "line", bus0="far", bus1="grid", x=0.1, s_nom=100.0)
        n.generators.loc["supply", "bus"] = "far"
    if taker in (
        "sink",
        "supply beside a sink",
    ):  # alone, it takes the export: the supply is the import alone
        n.add("Generator", "sink", bus="grid", p_nom=50.0, p_min_pu=-1.0, p_max_pu=0.0)
        n.generators_t["p"]["sink"] = [-4.5, -2.5, 0.0] if taker == "sink" else 0.0
    got, imp, out = _alone(n, cfg)
    p = got.frames["generators_t", "p"]["supply"]
    bought = np.subtract(imp, [0, 0, 2])
    arrived = np.multiply(np.subtract(out, [9, 5, 0]), 0.5)
    assert (arrived != 0.0).any() and (bought != 0.0).any()
    was = n.generators_t["p"]["supply"]
    assert list(p - was) == pytest.approx(
        list(bought if taker == "sink" else bought - arrived)
    )


@pytest.mark.parametrize(
    "change, reached",
    [
        (lambda n, com: None, True),
        (lambda n, com: n.generators.update({"p_min_pu": {"supply": 0.0}}), False),
        (lambda n, com: n.generators.update({"marginal_cost": {"supply": 0.0}}), False),
        (lambda n, com: com.pop("export_link"), False),
        (lambda n, com: n.storage_units_t["state_of_charge"].drop(columns="bess", inplace=True), False),
        (lambda n, com: com["value_flows"]["asset_owners"].clear(), False),
        (lambda n, com: com.update(contracts="x"), False),
    ],
    ids=["reached", "import only", "free", "no export", "no cycles", "no owner", "unreadable"],
)  # fmt: skip
def test_only_a_case_the_net_flow_can_move_reads_out_of_date(change, reached):
    from services.results.finance_case import network_rules

    n, cfg = _small([0, 1], [2, 0], [0, 0], [2, 0])
    n.generators.loc["supply", "p_min_pu"] = -1.0
    n.storage_units_t["state_of_charge"] = pd.DataFrame(
        {"bess": [1.0, 0.0]}, n.snapshots
    )
    com = cfg.model_dump(mode="json", exclude_unset=True)
    com["value_flows"] = {
        "participants": [{"id": "site", "name": "Site", "role": "site_owner"}],
        "asset_owners": [
            {"asset_id": "bess", "component": "StorageUnit", "owner": "site"}
        ],
    }
    change(n, com)
    assert network_rules(n, com, {}) == ({"battery_net_supply": 1} if reached else {})


def test_the_surplus_given_back_stays_inside_the_connection_and_off_a_negative_price():
    n, cfg = _small([0, 0], [3, 3], [4, 4], [0, 0], limits=(10, 5), price=[5.0, -5.0])
    assert _alone(n, cfg)[1:] == ([0, 0], [5, 3])


def test_what_the_connection_cannot_replace_stays_with_its_share_of_the_charge():
    # Two hours of 4 for the load; the connection of 3 has 3 and 1 left. It can replace 4 of the 8.
    n, cfg = _small([0, 2, 0], [0, 0, 6], [0, 0, 4], [4, 4, 0], limits=(3, 10))
    got, imp, out = _alone(n, cfg)
    assert got.stays["_"]["bess"] == pytest.approx(4.0)
    assert imp == pytest.approx([3, 3, 0]) and out == pytest.approx([0, 0, 8])
    assert list(got.frames["storage_units_t", "p_dispatch"]["bess"]) == [2, 2, 0]
    # An island: all of it stays, and nothing moves.
    n, cfg = _small([0, 0], [0, 0], [4, 0], [0, 4], limits=(0, 0))
    got, imp, out = _alone(n, cfg)
    assert (imp, out, got.stays["_"]["bess"]) == ([0, 0], [0, 0], 4.0)


def test_two_batteries_share_by_what_each_gave():
    from services.commercial import participants
    from services.results import battery_fade as B

    n, cfg = _small([2, 0, 0], [0, 0, 0], [0, 0, 8], [3, 3, 0], limits=(4, 10))
    n.add("StorageUnit", "small", bus="site", p_nom=5.0, max_hours=2.0)
    for attr, one in (("p_store", 0.0), ("p_dispatch", 1.0), ("p", 1.0)):
        n.storage_units_t[attr]["small"] = [one, one, 0.0]
    both = [("StorageUnit", "bess"), ("StorageUnit", "small")]
    got = B.without(n, cfg, participants.classify_buses(n, cfg), both, B.live)
    assert got.share["_"] == {"bess": 0.75, "small": 0.25}
    # The connection has room for 2 in the first hour and for all 4 in the second: 2 of the 8 stay.
    assert got.stays["_"] == pytest.approx({"bess": 1.5, "small": 0.5})


def test_a_tariff_that_gets_cheaper_with_volume_is_named():
    from models.commercial import CommercialConfig
    from services.results.battery_fade import falling_tiers

    def item(name, *rates):
        tiers = [{"threshold": 100.0 * i, "rate": 0.0} for i in range(len(rates))]
        period = {"name": "all", "rate": rates[0], "tier_rates": list(rates)}
        kind = {"kind": "energy", "unit": "per_kwh"}
        return {"id": name, **kind, "tiers": tiers, "periods": [period]}

    com = M._commercial(None)
    com["import_tariff"]["items"] = [
        item("falls", 0.2, 0.1),
        item("rises", 0.1, 0.2),
        item("late", 0.1, 0.2, 0.15),
        {**item("flat", 0.1), "tiers": None, "periods": [{"name": "all", "rate": 0.1}]},
    ]
    tariff = CommercialConfig.model_validate(com).import_tariff
    assert falling_tiers(tariff) == ["falls", "late"]
    assert falling_tiers(None) == []


def test_a_flow_or_a_price_that_is_missing_is_named():
    flows = ([0, 1], [2, 0], [0, 0], [2, 0])
    n, cfg = _small(*flows)
    n.links_t["ic_energy_price"].iloc[0, 0] = np.nan
    assert _alone(n, cfg) == "export_price"
    n, cfg = _small(*flows)
    n.storage_units_t["p_dispatch"].iloc[0, 0] = np.nan
    n.storage_units_t["p"].iloc[0, 0] = np.nan
    assert _alone(n, cfg) == "dispatch"
    n, cfg = _small(*flows)
    n.links_t["p0"] = n.links_t["p0"].drop(columns="out")
    assert _alone(n, cfg) == "flow"
    n, cfg = _small(*flows)
    n.add("Generator", "other", bus="grid", p_nom=1.0, marginal_cost=99.0)
    assert _alone(n, cfg) == "supply_price:several_priced_generators"


def test_the_solved_frames_come_back_also_after_an_error():
    from services.results import battery_fade as B

    n, cfg = _small([0, 1], [2, 0], [0, 0], [2, 0])
    before = n.links_t["p0"]
    got, _imp, _out = _alone(n, cfg)
    with pytest.raises(ValueError), B.in_force(n, got.frames):
        assert n.links_t["p0"] is not before
        raise ValueError
    assert n.links_t["p0"] is before


# ── whole cases ─────────────────────────────────────────────────────────────

HOUR = np.arange(24)


def _day(price, load, panels=4.0, battery=1.0, **limits):
    n = M._site()
    n.generators.loc["pv", "p_nom"] = panels
    n.storage_units.loc["bess", "p_nom"] = battery
    for link, limit in limits.items():
        n.links.loc[link.rstrip("_"), "p_nom"] = limit
    n.loads_t["p_set"] = pd.DataFrame({"load": load}, index=n.snapshots, dtype=float)
    n.links_t["ic_export_price"] = pd.DataFrame(
        {"export": price}, index=n.snapshots, dtype=float
    )
    return n


def _config(n, *, owners=None, demand=False):
    from tests.test_value_flow_reconciliation import DEMAND, TOU

    vf = copy.deepcopy(M._single_owner(n))
    names = {o["asset_id"]: o for o in vf["asset_owners"]}
    if "bess2" in n.storage_units.index and "bess2" not in names:
        vf["asset_owners"].append({**names["bess"], "asset_id": "bess2"})
    if owners:
        vf["export_revenue_to"] = "asset_owner"
        vf["participants"].append({"id": "dev", "name": "Dev", "role": "developer"})
        for o in vf["asset_owners"]:
            o["owner"] = owners.get(o["asset_id"], o["owner"])
    com = M._commercial(vf)
    com["import_tariff"]["items"] = [copy.deepcopy(TOU)] + (
        [copy.deepcopy(DEMAND)] if demand else []
    )
    return com


def _built(n, cfg, wears: bool, owner=None, **fin):
    """The case on the flows now in `n`; the cells are never bought again, so no purchase moves."""
    from services.results.battery_fade import live
    from services.results.finance_case import build_finance_case
    from tests.test_finance_case_adapter import COD

    units = list(n.storage_units.index)
    loss = {"pv": 0.0, **{b: 0.0 if wears else [0.0] for b in units}}
    fin = {
        "annualise": True,
        "cod_by_asset": {"pv": COD, **{b: COD for b in units}},
        "degradation_by_asset": loss,
        **fin,
    }
    return build_finance_case(n, cfg, M._fin(**fin), result_df=live, owner=owner)


def _cash(case):
    """(the known lines' sum per year, the unknown lines, the operating result)."""
    op = run_case(case).op
    known = [v for v in op.lines.values() if v is not None]
    return (
        np.sum(known, axis=0),
        {k for k, v in op.lines.items() if v is None},
        op,
    )


def _notes(case, op) -> set[str]:
    return {
        f
        for f in (*case.flags, *op.flags)
        if f.startswith("battery_fade") and "curve" not in f
    }


def _checked(n, cfg, owner=None, **fin):
    """The wear per year (≤ 0), the notes, the unworn case: with no wear every line is today's."""
    worn, new = (_built(n, cfg, w, owner, **fin) for w in (True, False))
    (a, gaps, op), (b, same, _) = _cash(worn), _cash(new)
    assert gaps == same
    today = dataclasses.replace(
        new,
        templates=tuple(
            dataclasses.replace(
                t,
                lines=tuple(dataclasses.replace(ln, battery=()) for ln in t.lines),
            )
            for t in new.templates
        ),
    )
    assert _cash(today)[0] == pytest.approx(b, abs=1e-6)
    assert (a - b).max() <= 1e-6
    return a - b, _notes(worn, op), new


@pytest.mark.live_solve
@pytest.mark.parametrize("noon", [15.0, 20.0, 40.0, 60.0])
def test_a_site_that_covers_its_load_from_a_midday_surplus(reset_backend, noon):
    """Finance's case: the battery stores panel output and serves the site in the morning and evening."""
    price = np.where(np.isin(HOUR, [10, 11, 13]), 10.0, 0.0)
    price[12] = noon
    n = _day(price, np.isin(HOUR, [6, 7, 18, 19]))
    n, cfg = M._solve(n, _config(n))
    wear, notes, _ = _checked(n, cfg)
    assert wear.min() < -1_000.0 and wear[-1] < wear[1]
    assert not any("losing" in f for f in notes)


@pytest.mark.live_solve
def test_surplus_sold_an_hour_later_beside_dear_energy_for_the_site(reset_backend):
    """The second pass's case: stored at 1.95 and sold at 55.39 an hour later, and bought at night
    for the site: an average charging cost made a worn battery worth more."""
    price = np.where(HOUR == 11, 55.39, 1.95)
    n = _day(price, np.where(HOUR < 9, 0.2, 0.9), panels=2.0)
    n, cfg = M._solve(n, _config(n))
    wear, _, _ = _checked(n, cfg)
    assert wear.min() < -100.0


@pytest.mark.live_solve
def test_a_cycle_that_turns_into_a_loss_stops_fading_and_the_years_are_named(
    reset_backend,
):
    """Bought at 80 at night, sold at 100: 11.4 a MWh today, a loss once the bought energy has grown."""
    n = _day(np.where(HOUR == 19, 100.0, 0.0), np.zeros(24), panels=0.001)
    n, cfg = M._solve(n, _config(n))
    rates = {**M._fin().escalation, "tariff": 0.04, "fuel": 0.04, "export": 0.01}
    wear, notes, new = _checked(n, cfg, escalation=rates)
    (named,) = [f for f in notes if "losing" in f]
    years = [int(y) for y in named.split(":")[1].split("+")]
    tl = build_timeline(new)
    assert years == list(range(years[0], tl.years[-1] + 1)) and years[0] > 2032
    first = tl.index(years[0])
    assert (wear[first:] == 0.0).all() and wear[first - 1] < 0.0


@pytest.mark.live_solve
def test_one_tight_hour_does_not_switch_the_fade_off(reset_backend):
    """The load of 1.6 at hour 19 is above the connection of 1.2: 0.4 has to come from the battery."""
    load = np.where(HOUR == 19, 1.6, np.where(np.isin(HOUR, [16, 17, 18]), 0.5, 0.2))
    n = _day(np.zeros(24), load, panels=0.001, import_=1.2)
    n, cfg = M._solve(n, _config(n))
    wear, notes, new = _checked(n, cfg)
    (told,) = [f for f in notes if "site_needs_it" in f]
    # 0.4 MWh a day at the least, and far from all that it gives.
    stays, gives = float(told.split(":")[2]), new.templates[0].storage["bess"]
    assert 0.99 * 0.4 * 365 <= stays < 0.6 * gives.discharge_mwh
    assert wear.min() < -100.0


@pytest.mark.live_solve
def test_each_owner_sees_the_wear_of_its_own_battery_only(reset_backend):
    """The developer owns plant and battery; the site gets the battery's export and pays the bill."""
    n = _day(np.where(np.isin(HOUR, [18, 19]), 400.0, 10.0), np.full(24, 0.5))
    n, cfg = M._solve(n, _config(n, owners={"pv": "dev", "bess": "dev"}))
    wear, notes, _ = _checked(n, cfg, "dev")
    # Its lines hold the battery's running cost and nothing it earns: each year is named, none fades.
    assert (wear == 0.0).all() and any("losing" in f for f in notes)
    n = _day(np.where(np.isin(HOUR, [18, 19]), 400.0, 10.0), np.full(24, 0.5))
    n, cfg = M._solve(n, _config(n, owners={"pv": "dev"}))
    wear, notes, _ = _checked(n, cfg, "dev")
    assert (wear == 0.0).all() and "battery_fade_other_owner:bess" in notes
    worn = _built(n, cfg, True, "dev")
    assert not any(ln.battery for ln in worn.templates[0].lines)
    n.storage_units.loc["bess", "active"] = False
    off = _built(n, cfg, True, "dev")
    assert "switched_off:bess" not in off.flags  # the site's, not in this case
    assert not any(f.startswith("battery_fade") for f in off.flags)


@pytest.mark.live_solve
def test_energy_sold_under_a_contract_may_miss_its_hour_on_the_flows_without_the_battery(
    reset_backend,
):
    """All the panels' energy leaves while the battery serves the site: the contract is met. Without the
    battery the panels serve the site first, which is no fault of the case."""
    from tests.test_value_flow_reconciliation import PPA

    noon, busy = np.isin(HOUR, [10, 11, 12, 13]), np.isin(HOUR, [11, 12])
    price = np.where(busy, 100.0, np.where(noon, 99.0, 1.0))
    n = _day(price, np.where(busy, 0.2, 0.0), panels=1.0, battery=0.25)
    n.links_t["p_max_pu"] = pd.DataFrame(
        {"import": np.where(noon, 0.0, 1.0)}, index=n.snapshots
    )
    com = _config(n)
    com["value_flows"]["externals"].append("trader")
    com["contracts"] = [
        {
            **PPA,
            "seller": "site",
            "buyer": "trader",
            "changes_dispatch": False,
            "asset_ids": ["pv"],
        }
    ]
    n, cfg = M._solve(n, com)
    export, sun = n.links_t.p0["export"], n.generators_t.p["pv"]
    assert (export[noon] >= sun[noon] - 1e-6).all() and sun.sum() > 1.0
    wear, _, _ = _checked(n, cfg)
    assert wear.min() < 0.0


@pytest.mark.live_solve
def test_a_battery_the_site_already_has_stays_out(reset_backend):
    from services.results.baseline import solve_baseline
    from services.results.battery_fade import live
    from services.results.finance_case import baseline_plan, build_finance_case
    from tests.test_finance_case_adapter import COD

    n = _day(np.where(np.isin(HOUR, [18, 19]), 300.0, 10.0), np.full(24, 0.5))
    n.add("StorageUnit", "bess2", **n.storage_units.loc["bess"].to_dict())
    n.storage_units.loc["bess2", "overnight_cost"] = 0.0
    n, cfg = M._solve(n, _config(n))
    plan = baseline_plan(n, cfg)
    assert ("StorageUnit", "bess2") in plan.kept
    dates = {"pv": COD, "bess": COD, "bess2": COD}
    case = build_finance_case(
        n,
        cfg,
        M._fin(cod_by_asset=dates, annualise=True),
        result_df=live,
        baseline=solve_baseline(n, cfg, plan),
    )
    worn = {p.asset for ln in case.templates[0].lines for p in ln.battery}
    assert worn == {"bess"}


@pytest.mark.live_solve
def test_the_co2_of_the_energy_a_battery_draws_is_its_part_of_the_co2_line(
    reset_backend,
):
    """No export and hardly a panel: the site buys the load, and what the battery loses on the way."""
    from services.results.baseline import solve_baseline
    from services.results.battery_fade import live
    from services.results.finance_case import baseline_plan, build_finance_case

    n = _day(np.zeros(24), np.full(24, 1.5), panels=0.001)
    com = _config(n)
    com["co2_price"] = {
        "eur_per_t_by_year": {2030: 100.0},
        "money_year": 2030,
        "source": "test",
        "grid_t_per_mwh": 0.4,
        "grid_source": "test",
    }
    n, cfg = M._solve(n, com)
    case = build_finance_case(
        n,
        cfg,
        M._fin(annualise=True),
        result_df=live,
        baseline=solve_baseline(n, cfg, baseline_plan(n, cfg)),
    )
    (line,) = [ln for ln in case.templates[0].lines if ln.key == "co2:grid_import"]
    w = n.snapshot_weightings.objective.to_numpy(float)
    bought = float((w * n.links_t.p0["import"]).sum())
    st = n.storage_units_t
    lost = float((w * (st.p_store["bess"] - st.p_dispatch["bess"])).sum())
    assert lost > 1.0 and float(n.links_t.p0["export"].abs().max()) < 1e-6
    (part,) = line.battery
    year = sum(t for t in w) / 8760.0
    assert line.amount * year == pytest.approx(-bought * 0.4 * 100.0, rel=1e-6)
    assert part.amount * year == pytest.approx(-lost * 0.4 * 100.0, rel=1e-6)


def _with_service(com, **fee):
    """`com` with a helper from outside who runs the battery for a fee."""
    com["contracts"] = [
        {
            "type": "eaas",
            "id": "service",
            "provider": "helper",
            "customer": "site",
            "tenor_years": 10,
            "asset_ids": ["bess"],
            **fee,
        }
    ]
    com["value_flows"]["participants"].append(
        {"id": "helper", "name": "Helper", "role": "developer"}
    )
    return com


@pytest.mark.live_solve
def test_the_site_without_the_battery_is_priced_from_its_own_flows(reset_backend):
    """The solved run is stored: a reader of the store sees the flows with the battery only. And a
    line that the ledger does not hold, the panels' ageing, is no part of the battery's."""
    from services.results.finance_case import build_finance_case

    n = _day(
        np.zeros(24), np.full(24, 1.5), panels=1.0
    )  # no surplus: all of it is bought
    n, cfg = M._solve(n, _with_service(_config(n), fee_eur_per_mwh=10.0))
    stored = {
        (accessor, attr): frame.copy()
        for accessor in ("links_t", "generators_t", "storage_units_t", "loads_t")
        for attr, frame in getattr(n, accessor).items()
    }

    def from_store(_n, accessor, attr, source="lopf", **_kw):
        return stored.get((accessor, attr))

    fin = M._fin(annualise=True, degradation_by_asset={"pv": 0.005, "bess": 0.0})
    case = build_finance_case(n, cfg, fin, result_df=from_store)
    lines = {ln.key: ln for ln in case.templates[0].lines}
    # Charged at 60 at night, given at 180 by day.
    (part,) = next(ln for k, ln in lines.items() if k.startswith("bill:energy")).battery
    st, w = n.storage_units_t, n.snapshot_weightings.objective.to_numpy(float)
    price = np.where(HOUR < 6, 60.0, 180.0)
    saved = float((w * price * (st.p_dispatch["bess"] - st.p_store["bess"])).sum())
    assert saved > 1_000.0
    assert part.amount * w.sum() / 8760.0 == pytest.approx(saved, rel=1e-6)
    # The service is paid 10 for each MWh the battery gives, so without it nothing.
    (fee,) = [ln for ln in lines.values() if ln.contract_id == "service"]
    given = float((w * st.p_dispatch["bess"]).sum()) * 8760.0 / w.sum()
    assert fee.amount == pytest.approx(-10.0 * given, rel=1e-6)
    assert [p.amount for p in fee.battery] == [pytest.approx(fee.amount)]
    ageing = [ln for k, ln in lines.items() if "bill_degradation" in k]
    assert ageing and any(ln.amount for ln in ageing)
    assert not any(ln.battery for ln in ageing)


@pytest.mark.live_solve
def test_a_fee_and_a_falling_tariff_are_named(reset_backend):
    n = _day(np.zeros(24), np.full(24, 1.5))
    com = _with_service(_config(n), fee_eur_per_year=1_000.0)
    energy = com["import_tariff"]["items"][0]
    energy["tiers"] = [{"threshold": t, "rate": 0.0} for t in (0.0, 100.0)]
    for period in energy["periods"]:
        period["tier_rates"] = [period["rate"], 0.9 * period["rate"]]
    n, cfg = M._solve(n, com)
    case = _built(n, cfg, True)
    assert {"battery_fade_fee_not_faded:bess", "battery_fade_straight_line:energy"} <= {
        *case.flags
    }


# ── many sites ──────────────────────────────────────────────────────────────


def _random_site(rng):
    n = _day(
        rng.normal(rng.choice([0.0, 30.0, 80.0]), 60.0, 24),  # below 0 too
        rng.uniform(0.0, 1.1, 24)
        * rng.choice([0.0, 1.0, 1.0])
        * (rng.random(24) > 0.3),
        panels=rng.choice([0.001, 1.0, 3.0, 6.0]),
        battery=rng.choice([0.3, 1.0, 2.0]),
        import_=rng.choice([1.2, 2.0, 10.0]),
        export=rng.choice([0.5, 2.0, 10.0]),
    )
    if rng.random() < 0.4:
        n.add("StorageUnit", "bess2", **n.storage_units.loc["bess"].to_dict())
        n.storage_units.loc["bess2", ["p_nom", "max_hours", "marginal_cost"]] = [
            0.5,
            3.0,
            2.0,
        ]
    owners = {"pv": "dev"} if rng.random() < 0.3 else None
    return n, _config(n, owners=owners, demand=rng.random() < 0.5)


def _frames(n, imp, out, charge, discharge, supply=None) -> dict:
    p0, p1 = n.links_t.p0.copy(), n.links_t.p1.copy()
    p0["import"], p0["export"], p1["import"], p1["export"] = imp, out, -imp, -out
    supply = n.generators_t.p.assign(grid_supply=imp if supply is None else supply)
    return {
        ("links_t", "p0"): p0,
        ("links_t", "p1"): p1,
        ("generators_t", "p"): supply,
        ("storage_units_t", "p"): discharge - charge,
        ("storage_units_t", "p_store"): charge,
        ("storage_units_t", "p_dispatch"): discharge,
    }


def _any_schedule(n, rng) -> dict:
    """The batteries run at random hours, also at a loss; the connection takes the rest."""
    charge = pd.DataFrame(0.0, index=n.snapshots, columns=n.storage_units.index)
    discharge = charge.copy()
    for k, b in enumerate(n.storage_units.index):
        hours = rng.permutation(24)[:6]
        mw = rng.uniform(0.1, 1.0, 3) * n.storage_units.at[b, "p_nom"]
        charge.iloc[hours[:3], k], discharge.iloc[hours[3:], k] = mw, mw * 0.9
    net = (
        n.loads_t.p_set["load"]
        - n.generators_t.p["pv"]
        + charge.sum(axis=1)
        - discharge.sum(axis=1)
    ).to_numpy(float)
    resold = rng.uniform(0.0, 0.2, 24) * (rng.random() < 0.5)
    imp, out = np.maximum(net, 0.0) + resold, np.maximum(-net, 0.0) + resold
    for link, flow in (("import", imp), ("export", out)):
        size = max(float(flow.max()), n.links.at[link, "p_nom"])
        n.links.loc[link, ["p_nom", "p_nom_opt"]] = size
    return _frames(n, imp, out, charge, discharge)


def _half_size(n) -> dict | None:
    """The batteries at half their size on the same schedule, netted hour by hour: written apart from
    `battery_fade`. None where the connection is too small for it."""
    charge, discharge = (n.storage_units_t[a] / 2 for a in ("p_store", "p_dispatch"))
    imp, out = (n.links_t.p0[link].to_numpy(float) for link in ("import", "export"))
    net = imp - out + (discharge - charge).sum(axis=1).to_numpy(float)
    resold, sold, bought = np.minimum(imp, out), out, imp
    imp, out = np.maximum(net, 0.0) + resold, np.maximum(-net, 0.0) + resold
    # Nobody sells more at a price below 0.
    below = n.links_t["ic_export_price"]["export"].to_numpy(float) < 0.0
    out = np.where(below, np.minimum(out, sold), out)
    fits = all(
        flow.max() <= n.links.at[link, "p_nom"] + 1e-9
        for link, flow in (("import", imp), ("export", out))
    )
    supply = n.generators_t.p["grid_supply"].to_numpy(float) + imp - bought
    return _frames(n, imp, out, charge, discharge, supply) if fits else None


def _owned(case) -> list[TemplateLine]:
    """The lines of year 1, without the panels' ageing pair (it adds up to 0)."""
    lines = [ln for ln in case.templates[0].lines if "bill_degradation" not in ln.key]
    assert all(ln.amount is not None for ln in lines)
    return lines


@pytest.mark.live_solve
def test_wear_never_raises_a_year_on_many_random_sites(reset_backend):
    """Prices below 0, own surplus, bought energy, resale in the same hour, peak charges, tight
    connections, two owners, one or two batteries, schedules that earn and that lose. And apart from
    the module: half a battery, priced again, brings at least half of what the whole one does."""
    from services.results.battery_fade import in_force

    seen = dict.fromkeys(("falls", "loses", "equal", "above", "resale"), 0)
    for seed in range(12):
        rng = np.random.default_rng(seed)
        n, com = _random_site(rng)
        n, cfg = M._solve(n, com)
        rates = {
            **M._fin().escalation,
            "export": float(rng.choice([-0.02, 0.0, 0.02, 0.06])),
            "tariff": float(rng.choice([0.0, 0.02, 0.05])),
        }
        for schedule in ("solved", "any"):
            frames = _any_schedule(n, rng) if schedule == "any" else {}
            with in_force(n, frames):
                wear, notes, new = _checked(n, cfg, "site", escalation=rates)
                seen["falls"] += wear.min() < -1.0
                seen["loses"] += any("losing" in f for f in notes)
                half = _half_size(n)
                if half is None or any("site_needs_it" in f for f in notes):
                    continue
                lines = _owned(new)
                line = sum(ln.amount for ln in lines) - 0.5 * sum(
                    p.amount for ln in lines for p in ln.battery
                )
                with in_force(n, half):
                    again = _built(n, cfg, False, "site", escalation=rates)
                priced = sum(ln.amount for ln in _owned(again))
                if "battery_fade_straight_line:resale" in notes:
                    seen["resale"] += 1  # the one case in which the line can lie above
                    continue
                assert priced >= line - 0.01, (seed, schedule)
                seen["equal" if priced < line + 0.01 else "above"] += 1
    assert all(seen.values()), seen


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
