"""From the sizing's benefit of a battery to its NPV in the investment case, item by item (issue 05).

The two steps disagree on purpose or by an open issue in several places; every one is an item here, so that a new
difference shows as an unexplained rest. A change that closes an open item removes it from `items`."""

from __future__ import annotations

import time

import pytest

from services.finance.degradation import GENERIC_LFP, cycle_fade
from services.finance.replacements import annuity, annuity_pv_factor
from services.solver import battery_wear

NOMINAL, PRICES = 0.07, 0.02
REAL = (1 + NOMINAL) / (1 + PRICES) - 1


def _wait(client, url):
    for _ in range(900):
        r = client.get(url).json()
        if r.get("status") not in ("running", "queued"):
            return r
        time.sleep(0.2)
    raise TimeoutError(url)


@pytest.fixture
def runs(client, session_ctx, monkeypatch):
    """The hybrid plant with a cell that is worth buying, and without a battery: (case, result, objective, wear)."""
    from services.finance import engine

    monkeypatch.setitem(GENERIC_LFP.__dict__, "cycle_life", 12000.0)
    kept, run_case = [], engine.run_case

    def keep(case, *a, **k):
        kept.append((case, run_case(case, *a, **k)))
        return kept[-1][1]

    monkeypatch.setattr(engine, "run_case", keep)
    r = client.post(
        "/api/projects/from_template/eh_ipp_hybrid", params={"name": "bridge"}
    )
    assert r.status_code in (200, 201), r.text
    out = []
    for most in (None, 1e-6):
        n = session_ctx(client).network
        if most is not None:
            n.storage_units.loc["bess", "p_nom_max"] = most
        assert client.post("/api/simulation/run").status_code == 200
        status = _wait(client, "/api/simulation/status")
        assert status["status"] == "completed", status
        kept.clear()
        assert client.post("/api/results/investment_case", json={}).status_code == 200
        assert _wait(client, "/api/results/investment_case")["status"] == "done"
        n = session_ctx(client).network
        case, result = kept[0]
        out.append((case, result, status["objective"], battery_wear.charged(n)[0]))
    return out


def test_every_euro_between_the_two_steps_has_a_name(runs):
    (case, free, obj, wear), (case_none, none, obj_none, _w) = runs
    years = free.tl.years
    base, start = int(years[0]), 2030
    worth = [(1 + NOMINAL) ** -(int(y) - base) for y in years]

    def pv(series):
        return sum(float(v) * d for v, d in zip(series, worth))

    battery = next(a for a in case.assets if a.name == "bess")
    power, cells = (p.overnight_cost for p in battery.parts)
    record = next(d for d in case.degradation if d.asset == "bess")
    a = {t.key: t.amount for t in case.templates[0].lines}
    b = {t.key: t.amount for t in case_none.templates[0].lines}
    lines = [k for k in a if abs(a[k] - b.get(k, 0.0)) > 1.0]
    trade = [k for k in lines if "fom" not in k]
    revenue = sum(a[k] - b.get(k, 0.0) for k in trade)
    upkeep = -a["asset:fom:StorageUnit:bess"]
    stated = cells * annuity(REAL, wear["stated_years"])
    # The library's prices are in 2025 money: the sizing reads them as they are, the case in 2030 money (MONEY-YEAR-2).
    dearer = (1 + PRICES) ** 5
    worn = wear["eur_per_year"] * dearer
    yearly = (
        upkeep + power * annuity(REAL, battery.parts[0].lifetime_years) + stated + worn
    )
    benefit = revenue - yearly / dearer
    # The sizing side first: its objective contains exactly these terms.
    assert obj_none - obj == pytest.approx(benefit, abs=5.0)

    all_years = sum(
        (1 + PRICES) ** (y - start) * (1 + NOMINAL) ** -(y - base)
        for y in range(start, start + 25)
    )
    counts = case.templates[0].storage["bess"].cycle_counts
    counted = GENERIC_LFP.eol_fade / (
        GENERIC_LFP.calendar_fade + cycle_fade(GENERIC_LFP, counts)
    )
    at_full_depth = cells * annuity(REAL, wear["life_years"])
    price = power + cells
    # What the whole price is worth when paid in 2028 or 2029, each in that year's money (E5-24).
    paid_2028 = price / (1 + PRICES) ** 2
    paid_2029 = price / (1 + PRICES) / (1 + NOMINAL)
    ends = {t.part: t for t in free.op.terminal_terms if t.asset == "bess"}

    def left(rate, cost):
        return sum(
            c
            * annuity(rate, t.lifetime_years)
            * annuity_pv_factor(rate, t.remaining_years)
            for c, t in cost
        )

    last = worth[-1]
    booked = sum(t.value for t in ends.values())
    real_rate = left(REAL, [(t.base, t) for t in ends.values()])
    today = (
        left(REAL, [(power, ends["power"]), (cells, ends["energy"])])
        * (1 + PRICES) ** 24
    )
    items = {
        "the sizing's own benefit": benefit * all_years,
        "the costs in 2030 money": -yearly * (1 - 1 / dearer) * all_years,
        "straight lines instead of the curve": (stated + worn - at_full_depth)
        * all_years,
        "full depth instead of counted cycles": (
            at_full_depth - cells * annuity(REAL, counted)
        )
        * all_years,
        "whole years of cell life": cells
        * (annuity(REAL, counted) - annuity(REAL, record.life_years))
        * all_years,
        # Open (issue 08): construction timing and contingency are not in the sizing.
        "40 % paid a year earlier": -0.4 * (paid_2028 - paid_2029),
        "contingency": -0.05 * (0.4 * paid_2028 + 0.6 * paid_2029),
        # The battery's cash follows its remaining capacity (E5-23); the sizing doesn't count that.
        "sales fade": pv(
            sum(free.op.lines[k] - none.op.lines.get(k, 0.0) for k in trade)
            - [
                revenue * (1 + PRICES) ** max(0, y - start) * (y >= start)
                for y in years
            ]
        ),
        # Open (issue 02): the value at the end of the study.
        "end value at the nominal rate": (booked - real_rate) * last,
        "end value in the money of the purchase": (real_rate - today) * last,
    }
    npv = free.metrics["project_pre_tax_npv"] - none.metrics["project_pre_tax_npv"]
    assert npv == pytest.approx(sum(items.values()), abs=5_000), {
        k: round(v) for k, v in items.items()
    }


def test_the_wear_is_never_cash(client, session_ctx, monkeypatch):
    """The investment case of one dispatch is the same with and without the record of the charge."""
    from services.finance import engine

    kept, run_case = [], engine.run_case

    def keep(case, *a, **k):
        kept.append((case, run_case(case, *a, **k)))
        return kept[-1][1]

    monkeypatch.setattr(engine, "run_case", keep)
    r = client.post("/api/projects/from_template/eh_h2_hub", params={"name": "cash"})
    assert r.status_code in (200, 201), r.text
    n = session_ctx(client).network
    n.storage_units.loc["bess_new", ["p_nom_min", "p_nom_max"]] = [2.0, 2.0]
    assert client.post("/api/simulation/run").status_code == 200
    assert _wait(client, "/api/simulation/status")["status"] == "completed"
    n = session_ctx(client).network
    charge = next(w for w in battery_wear.charged(n) if w["asset"] == "bess_new")
    assert charge["eur_per_year"] > 0
    results = []
    for drop in (False, True):
        if drop:
            n.meta.pop(battery_wear.META_KEY)
            n._objective = 0.0
        kept.clear()
        assert client.post("/api/results/investment_case", json={}).status_code == 200
        assert _wait(client, "/api/results/investment_case")["status"] == "done"
        results.append((dict(kept[0][1].metrics), kept[0][0].templates[0].lines))
    assert results[0] == results[1]
    assert not any(
        abs(t.amount) == pytest.approx(charge["eur_per_year"]) for t in results[0][1]
    )
