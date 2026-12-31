# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The demand record a solve stores comes back from the project file, so an imported project can hold anything in it.
One reader checks the fields the full-year rule (E1-07) added. A record it cannot read is never taken as "not
scaled" or as factor 1: the demand charge is then not established, and one sentence asks to solve again.
"""

from __future__ import annotations

import copy
import json

import pytest

from routers import results as R
from services.commercial import billing as B
from services.commercial import gap as G
from services.commercial import lp_bindings as L
from services.commercial.cost_rows import commercial_cost_terms
from services.results.billing import compute_billing
from tests.test_demand_charge_full_year import ONE_MONTH, _flat, _item
from tests.test_lp_bindings_peak_demand import _commercial, _solve, _tariff

HALF_PAIR = "\ud83d"  # half of a surrogate pair: cannot be written as UTF-8
ODD = [
    ["2030-01"],
    "text",
    {"a": {"b": [1]}},
    float("inf"),
    float("nan"),
    10**400,
    -1.0,
    True,
    HALF_PAIR,
]


@pytest.fixture(scope="module")
def solved():
    n = _flat()
    _, cfg = _solve(n, _commercial(_tariff(_item())))
    return n, cfg, copy.deepcopy(dict(n.meta))


@pytest.fixture
def site(solved):
    n, cfg, meta = solved
    n.meta.clear()
    n.meta.update(copy.deepcopy(meta))
    yield n, cfg
    n.meta.clear()
    n.meta.update(copy.deepcopy(meta))


def _first_peak(n) -> dict:
    return next(iter(n.meta[L.META_DEMAND].values()))


def _damage_info(field, value):
    def damage(n):
        n.meta[L.META_DEMAND_INFO][field] = value

    return damage


def _damage_month(value):
    def damage(n):
        n.meta[L.META_DEMAND_INFO]["month_factors"] = {"_": {"2030-01": value}}

    return damage


def _damage_peak(value):
    def damage(n):
        _first_peak(n)["months_factor"] = value

    return damage


DAMAGED = (
    [(f"month_factors={v!r}", _damage_info("month_factors", v)) for v in ODD]
    + [(f"factor of a month={v!r}", _damage_month(v)) for v in ODD + [12.5]]
    + [
        (
            "a month that is no month",
            _damage_info("month_factors", {"_": {"2030-13": 12.0}}),
        ),
        (
            "a month with half a pair",
            _damage_info("month_factors", {"_": {HALF_PAIR: 12.0}}),
        ),
        (
            "a period with half a pair",
            _damage_info("month_factors", {HALF_PAIR: {"2030-01": 12.0}}),
        ),
        ("months of a period as a list", _damage_info("month_factors", {"_": [12.0]})),
    ]
    + [
        (f"{field}={v!r}", _damage_info(field, v))
        for field in ("scaled_months", "seasonal_items")
        for v in ["2030-02", {"a": 1}, 3, [1], [["2030-02"]], [HALF_PAIR], [None]]
    ]
    + [(f"months_factor={v!r}", _damage_peak(v)) for v in ODD + [12.5]]
    + [
        ("the info is a list", lambda n: n.meta.__setitem__(L.META_DEMAND_INFO, ["x"])),
        ("the peaks are a list", lambda n: n.meta.__setitem__(L.META_DEMAND, [1, 2])),
        (
            "a peak is a text",
            lambda n: n.meta[L.META_DEMAND].__setitem__("odd", "text"),
        ),
    ]
)


def test_a_record_as_the_solve_wrote_it_reads_as_before(site):
    n, cfg = site
    peaks, info, readable = L.demand_record(n)
    assert readable
    assert peaks == n.meta[L.META_DEMAND] and info == n.meta[L.META_DEMAND_INFO]
    terms = commercial_cost_terms(n, cfg.commercial)
    assert terms["block"]["demand_charge"] == pytest.approx(12 * ONE_MONTH)
    assert "demand_record_unreadable" not in terms["flags"]
    assert terms["block"]["demand_charge_note"] != L.DEMAND_RECORD_UNREADABLE


def test_a_network_without_a_record_is_readable(site):
    n, _ = site
    n.meta.pop(L.META_DEMAND), n.meta.pop(L.META_DEMAND_INFO)
    assert L.demand_record(n) == (None, {}, True)


def test_a_record_from_before_the_rule_is_readable(site):
    n, _ = site
    for field in ("month_factors", "scaled_months", "seasonal_items", "lp_recipe"):
        n.meta[L.META_DEMAND_INFO].pop(field, None)
    _first_peak(n).pop("months_factor")
    peaks, info, readable = L.demand_record(n)
    assert readable and L.demand_amount(next(iter(peaks.values()))) == pytest.approx(
        ONE_MONTH
    )
    assert L.demand_recipe_of(info) == 1


@pytest.mark.parametrize("recipe", [0, -3, 99, 2.0, "3", True, None, [3], 10**400])
def test_a_recipe_no_solve_writes_counts_as_the_first_one(site, recipe):
    n, _ = site
    n.meta[L.META_DEMAND_INFO]["lp_recipe"] = recipe
    _, info, readable = L.demand_record(n)
    assert readable and L.demand_recipe_of(info) == 1


@pytest.mark.parametrize(
    "damage", [d for _, d in DAMAGED], ids=[name for name, _ in DAMAGED]
)
def test_a_damaged_record_states_no_demand_charge_and_asks_to_solve_again(site, damage):
    n, cfg = site
    damage(n)
    assert L.demand_record(n) == (None, {}, False)

    # The cost breakdown: no figure, the reason, and the other rows as they were.
    terms = commercial_cost_terms(n, cfg.commercial)
    assert terms["block"]["demand_charge"] is None
    assert terms["block"]["demand_charge_note"] == L.DEMAND_RECORD_UNREADABLE
    assert "demand_record_unreadable" in terms["flags"]
    assert "demand_months_scaled" not in terms["block"]
    assert not any(label == "demand_charge" for label, *_ in terms["items"])

    # The bill: it can be written, says the same sentence, and the gap states no figure of the solve.
    bill = compute_billing(n, cfg, state={}, result_df=R._result_df)
    json.dumps(bill, allow_nan=False).encode("utf-8")
    assert bill["demand_charge_note"] == L.DEMAND_RECORD_UNREADABLE_BILL
    assert "demand_recipe_changed" in bill["flags"]
    (per,) = bill["gap"]["periods"].values()
    assert per["demand"]["lp"] is None
    assert [c["cause"] for c in per["demand"]["causes"]] == ["demand_record_unreadable"]

    flags, solve = B._drift_flags(n, L._parse(cfg.commercial))
    assert "demand_recipe_changed" in flags and not solve["drift"]["demand"]
    gap = G.billing_vs_lp_gap(n, cfg.commercial, B.bill_site(n, cfg.commercial))
    json.dumps(gap, allow_nan=False, default=str).encode("utf-8")


@pytest.mark.parametrize("months", [0, 0.0, 12, 12.0])
def test_none_and_all_twelve_months_are_numbers_of_months(site, months):
    n, _ = site
    _first_peak(n)["months_factor"] = months
    n.meta[L.META_DEMAND_INFO]["month_factors"] = {"_": {"2030-01": months}}
    peaks, _info, readable = L.demand_record(n)
    assert readable and L.demand_amount(next(iter(peaks.values()))) == pytest.approx(
        months * ONE_MONTH
    )


def test_no_total_stands_without_the_demand_charge(site):
    """The solve queue, the status bar and the lifecycle cost have no place to say that a total is incomplete."""
    from services.cost_totals import horizon_cost_cells, horizon_system_cost
    from services.results.cost_breakdown import compute_cost_breakdown
    from services.study_chain import lifecycle_cost

    n, cfg = site
    whole = horizon_system_cost(n, cfg)
    breakdown = compute_cost_breakdown(n, cfg)
    assert whole == pytest.approx(breakdown["total"])
    assert sum(
        ox
        for label, _p, _cx, ox in commercial_cost_terms(n, cfg.commercial)["items"]
        if label == "demand_charge"
    ) == (pytest.approx(12 * ONE_MONTH))
    assert lifecycle_cost.from_network(n, cfg) is not None

    _first_peak(n)["months_factor"] = float("nan")
    assert horizon_cost_cells(n, cfg) is None
    assert horizon_system_cost(n, cfg) is None
    assert lifecycle_cost.from_network(n, cfg) is None
    # The cost breakdown keeps its total, as for a CO2 price that cannot be read, and says what it leaves out.
    damaged = compute_cost_breakdown(n, cfg)
    assert damaged["total"] == pytest.approx(whole - 12 * ONE_MONTH)
    assert damaged["commercial"]["demand_charge"] is None
    assert damaged["commercial"]["demand_charge_note"] == L.DEMAND_RECORD_UNREADABLE
    assert "the total leave it out and are too low" in L.DEMAND_RECORD_UNREADABLE
    assert "demand_record_unreadable" in damaged["commercial"]["flags"]


def test_no_sum_of_the_commercial_terms_stands_without_it_either(site):
    from services.results.value_flows import _lp_commercial

    n, cfg = site
    whole = _lp_commercial(n, cfg.commercial)
    assert set(whole) == {"_"} and whole["_"] >= 12 * ONE_MONTH
    assert (
        "demand_charge" in commercial_cost_terms(n, cfg.commercial)["block"]["by_item"]
    )
    n.meta[L.META_DEMAND_INFO]["scaled_months"] = "2030-02"
    assert _lp_commercial(n, cfg.commercial) == {"_": None}
    # By item the charge is there and unknown: a reader that adds it up says "unknown", not 0.
    by_item = commercial_cost_terms(n, cfg.commercial)["block"]["by_item"]
    assert "demand_charge" in by_item and by_item["demand_charge"] is None


def test_the_assistants_cost_check_still_knows_of_a_charge_it_cannot_read(site):
    """A tariff whose only committed term is the demand charge: without its items the hand basis must not stand."""
    from types import SimpleNamespace

    from harness.system_cost_calculations import _extra_terms, _guard

    n, cfg = site
    ctx = SimpleNamespace(network=n, solver_state={"solver_config": cfg})
    raw = {
        "valid_solve": True,
        "objective": 1.0,
        "objective_scale": 1.0,
        "objective_constant": 0.0,
        "mip": False,
    }
    assert _extra_terms(ctx) is True
    n.meta[L.META_DEMAND_INFO]["scaled_months"] = "2030-02"
    assert commercial_cost_terms(n, cfg.commercial)["items"] == []
    assert _extra_terms(ctx) is True
    assert (
        _guard({**raw, "extra_objective_terms": _extra_terms(ctx)}, [1.0])
        == "extra_objective_terms"
    )
    # Without a tariff there is no such term and no record to read.
    n.meta.pop(L.META_DEMAND), n.meta.pop(L.META_DEMAND_INFO)
    assert (
        _extra_terms(
            SimpleNamespace(
                network=n,
                solver_state={"solver_config": SimpleNamespace(commercial=None)},
            )
        )
        is False
    )
