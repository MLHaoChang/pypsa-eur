"""The reliability diagram per investment period (gridspine-coherence 04).

Owner decision STAGED-OUTAGE-1: the headline is the worst period and every
period is listed. A period holds only the assets in service in it and its own
peak, never a retired or future unit and never the horizon's highest peak.

The failure data are the ones that the figures were worked out with. The gas
line's own (issue 30) moved them by hand: it is out 9.75e-6 of the time, not
1.15e-5, so where the engines have to run the availability is 1.7e-6 higher
(0.015 h a year), and beside the import 1.75e-6 x 0.002 x 0.884 = 3.1e-9.
"""

from __future__ import annotations

import json
import pathlib

import pandas as pd
import pytest
import pypsa

from services.adequacy import ram_exchange as X
from services.adequacy import rbd
from services.adequacy.activity import period_blocks
from services.study import option_ranking as OR
from services.study_chain import availability as AV
from services.study_chain import mix as M
from services.study_chain import record as R
from services.study_chain.availability import system_metric
from tests._outage_data_before import PUBLISHED, with_former_outage_data

PERIODS = (2027, 2030, 2035)


def staged():
    """The staged campus with a weaker grid import, its four gensets retired
    after 2027 and one genset built for 2035 (the review's modified case, at
    the sizes its plan built), at the failure data the case was worked out with.
    Only the servers are critical, as when these figures were worked out: the
    template marks its cooling too (E4-54)."""
    from project_templates import eh_templates as T

    n = with_former_outage_data(T.build_eh_datacenter_staged(), links=PUBLISHED)
    n.loads["eh_critical"] = False
    n.links.loc["grid_import", "p_nom"] *= 0.6
    for k in range(1, 5):
        n.generators.loc[f"genset_{k}", ["build_year", "lifetime"]] = [2010, 18]
    n.generators.loc["genset_new_2035", "p_nom_opt"] = 14.79361375788024
    return n


def varied():
    """``staged`` with each period's figure depending on something else: the
    2027 connection energized below the peak, and other outage rates for the
    gensets of 2027 than for the one of 2035."""
    n = staged()
    n.links_t["eh_energization_mw"].loc[2027, "grid_import"] = 10.0
    n.generators.loc[[f"genset_{k}" for k in range(1, 5)], "outage_rate_value"] = 0.08
    n.generators.loc["genset_new_2035", "outage_rate_value"] = 0.15
    return n


def only(n, period):
    """A separately built flat network: that period's assets, hours and
    energized import, added row by row, with no period anywhere."""
    q = pypsa.Network()
    q.set_snapshots(n.snapshots[n.snapshots.get_level_values(0) == period].droplevel(0))
    energized = n.links_t["eh_energization_mw"].loc[period]
    for cls in ("Carrier", "Bus", "Generator", "StorageUnit", "Link", "Load"):
        df = n.c[cls].static
        if cls not in ("Carrier", "Bus"):
            df = df[n.c[cls].get_active_assets(period)]
        for name, row in df.iterrows():
            q.add(cls, name)
            for col, v in row.items():
                q.c[cls].static.loc[name, col] = v
    for link in energized.columns:
        q.links.loc[link, "p_nom"] = min(
            q.links.at[link, "p_nom"], energized[link].min()
        )
    for comp, attr in (
        ("loads", "p_set"),
        ("generators", "p_max_pu"),
        ("links", "p_max_pu"),
    ):
        ts = getattr(n, f"{comp}_t")[attr].loc[period]
        ts = ts[[c for c in ts.columns if c in getattr(q, comp).index]]
        getattr(q, f"{comp}_t")[attr] = ts
    return q


def hours(model) -> float:
    return system_metric(model)["lole_hours_per_year"]


@pytest.mark.parametrize(
    ("period", "peak", "h_per_year"),
    [(2027, 12.5, 20.55), (2030, 25.0, 36.29), (2035, 37.5, 300.54)],
)
def test_a_period_counts_its_own_assets_and_peak(period, peak, h_per_year):
    m = rbd.template_rbd(staged(), period=period)
    assert m.assumptions["critical_peak_mw"] == pytest.approx(peak, abs=0.05)
    assert hours(m) == pytest.approx(h_per_year, abs=0.05)


@pytest.mark.parametrize("build", [staged, varied])
@pytest.mark.parametrize("period", PERIODS)
def test_a_period_equals_a_network_holding_only_that_period(build, period):
    got = rbd.template_rbd(build(), period=period)
    want = rbd.template_rbd(only(build(), period))
    assert hours(got) == pytest.approx(hours(want), rel=1e-12)
    assert got.assumptions["critical_peak_mw"] == want.assumptions["critical_peak_mw"]
    assert [(c.name, c.capacity_mw, c.q) for c in rbd.components(got.root)] == [
        (c.name, c.capacity_mw, c.q) for c in rbd.components(want.root)
    ]


def _import_mw(m) -> float:
    return next(
        c.capacity_mw for c in rbd.components(m.root) if c.name == "grid_import"
    )


def test_an_import_counts_no_more_than_it_is_energized_for():
    n = varied()
    eff = n.links.at["grid_import", "efficiency"]
    assert _import_mw(rbd.template_rbd(n, period=2027)) == pytest.approx(10.0 * eff)
    # 55 MW energized from 2030: the 33 MW link is the limit.
    assert _import_mw(rbd.template_rbd(n, period=2030)) == pytest.approx(33.0 * eff)
    # Below the 12.5 MW peak the import alone no longer supplies the site.
    capped = hours(rbd.template_rbd(n, period=2027))
    n.links_t["eh_energization_mw"].loc[2027, "grid_import"] = 33.0
    assert capped > hours(rbd.template_rbd(n, period=2027))


@pytest.mark.parametrize(
    ("dates", "periods"),
    [
        ({"build_year": 2020, "lifetime": 8}, [2027]),
        ({"build_year": 2030, "lifetime": 40}, [2030, 2035]),
        ({"active": False}, []),
    ],
)
def test_a_schedule_never_brings_back_an_import_out_of_service(dates, periods):
    n = varied()  # its schedule caps the import in every period
    n.links_t["eh_energization_mw"]["grid_import"] = 10.0
    for col, v in dates.items():
        n.links.loc["grid_import", col] = v
    blocks = {b[0]: b for b in period_blocks(n.snapshots)}
    held = [
        p for p in PERIODS if "grid_import" in rbd._PeriodView(n, blocks[p]).links.index
    ]
    assert held == periods


@pytest.mark.parametrize("comp", list(rbd._PeriodView._FRAMES))
def test_a_period_holds_only_what_is_in_service_in_every_class(comp):
    n = staged()
    cls = rbd._PeriodView._FRAMES[comp][0]
    ends = (
        {"bus": "it_bus"}
        if comp in ("generators", "storage_units", "loads")
        else {"bus0": "grid_bus", "bus1": "it_bus"}
    )
    for name, year, life in (("old", 2010, 18), ("new", 2035, 40)):
        n.add(cls, name, build_year=year, lifetime=life, **ends)
    held = []
    for block in period_blocks(n.snapshots):
        index = getattr(rbd._PeriodView(n, block), comp).index
        held.append((block[0], "old" in index, "new" in index))
    assert held == [(2027, True, False), (2030, False, False), (2035, False, True)]


def test_every_period_has_its_own_diagram():
    got = rbd.period_rbds(staged())
    assert tuple(got) == PERIODS
    assert [round(hours(m), 2) for m in got.values()] == [20.55, 36.29, 300.54]


# ── what leaves the diagram ───────────────────────────────────────────────


def _names(m) -> set:
    return {c.name for c in rbd.components(m.root)}


@pytest.mark.parametrize(
    ("comp", "name"), [("generators", "genset_1"), ("links", "feeder_x")]
)
def test_an_inactive_unit_or_branch_leaves_a_flat_diagram(comp, name):
    n = flat()
    if comp == "links":
        row = n.links[n.links.bus1 == "it_bus"].iloc[0]
        n.add("Link", name, bus0=row.bus0, bus1="it_bus", p_nom=50.0, efficiency=1.0)
    (m,) = rbd.period_rbds(n).values()
    assert name in _names(m)
    getattr(n, comp).loc[name, "active"] = False
    (m,) = rbd.period_rbds(n).values()
    assert name not in _names(m)


def test_an_inactive_load_leaves_the_peak():
    n = flat()
    (before,) = rbd.period_rbds(n).values()
    n.add("Load", "extra", bus="it_bus", p_set=5.0)
    (more,) = rbd.period_rbds(n).values()
    n.loads.loc["extra", "active"] = False
    (after,) = rbd.period_rbds(n).values()
    peaks = [m.assumptions["critical_peak_mw"] for m in (before, more, after)]
    assert peaks == [peaks[0], pytest.approx(peaks[0] + 5.0), peaks[0]]


def test_a_vintage_counts_from_its_own_year_on_units_and_branches():
    n = staged()

    def built(cls, name, attr, sizes):
        df = n.c[cls].static
        df.loc[name, [f"{attr}_opt", f"{attr}_extendable"]] = [
            sum(sizes.values()),
            True,
        ]
        n.meta.setdefault("vintage_results", {}).setdefault(cls, {})[name] = {
            "initial_capacity": 0.0,
            "periods": [
                {"build_year": y, "p_nom_opt": mw, "lifetime": 25.0}
                for y, mw in sizes.items()
            ],
        }

    feeder = n.links.index[n.links.bus1 == "it_bus"][0]
    n.generators.loc["genset_1", ["build_year", "lifetime"]] = [2027, 40]
    built("Generator", "genset_1", "p_nom", {2027: 4.0, 2035: 6.0})
    built("Link", feeder, "p_nom", {2027: 20.0, 2035: 30.0})
    eff = n.links.at[feeder, "efficiency"]
    for period, unit, branch in ((2027, 4.0, 20.0), (2030, 4.0, 20.0), (2035, 10, 50)):
        caps = {
            c.name: c.capacity_mw
            for c in rbd.components(rbd.template_rbd(n, period=period).root)
        }
        assert caps["genset_1"] == pytest.approx(unit)
        assert caps[feeder] == pytest.approx(branch * eff)


def test_a_later_vintage_outlives_its_retired_row():
    n = staged()
    n.generators.loc["genset_1", ["p_nom_opt", "p_nom_extendable"]] = [6.0, True]
    n.meta["vintage_results"] = {
        "Generator": {
            "genset_1": {
                "initial_capacity": 0.0,
                "periods": [{"build_year": 2035, "p_nom_opt": 6.0, "lifetime": 25.0}],
            }
        }
    }
    blocks = {b[0]: b for b in period_blocks(n.snapshots)}
    rows = {p: rbd._PeriodView(n, b).generators for p, b in blocks.items()}
    # The row itself retires in 2028; before 2035 it has no capacity.
    assert rows[2027].at["genset_1", "p_nom_opt"] == 0.0
    assert "genset_1" not in rows[2030].index
    assert rows[2035].at["genset_1", "p_nom_opt"] == 6.0


def test_an_import_without_a_schedule_for_the_period_keeps_its_capacity(monkeypatch):
    from services.adequacy import energization

    n = staged()
    eff = n.links.at["grid_import", "efficiency"]
    monkeypatch.setattr(
        energization, "energized_mw_by_period", lambda n, link, **_highest: None
    )
    got = _import_mw(rbd.template_rbd(n, period=2027))
    assert got == pytest.approx(33.0 * eff)


def test_a_flat_network_refuses_in_its_own_words():
    n = flat()
    n.links.loc[n.links.bus1 == "it_bus", "active"] = False
    n.generators.loc[n.generators.bus == "it_bus", "active"] = False
    n.storage_units.loc[n.storage_units.bus == "it_bus", "active"] = False
    with pytest.raises(ValueError) as exc:
        rbd.period_rbds(n)
    assert type(exc.value) is rbd.NoDiagram and "ALL" not in str(exc.value)


# ── the headline ──────────────────────────────────────────────────────────


def flat():
    """The one-period site with only its servers critical, as ``staged``."""
    from project_templates import eh_templates as T

    n = with_former_outage_data(T.BUILDERS["eh_datacenter"](), links=PUBLISHED)
    n.loads["eh_critical"] = False
    return n


def test_the_headline_is_the_worst_period_and_lists_every_one():
    m = AV.period_metric(rbd.period_rbds(staged()), target=0.99)
    assert m["period"] == 2035 and not m["meets_target"]
    assert m["lole_hours_per_year"] == pytest.approx(300.54, abs=0.05)
    assert [
        (p["period"], round(p["lole_hours_per_year"], 2), p["meets_target"])
        for p in m["periods"]
    ] == [(2027, 20.55, True), (2030, 36.29, True), (2035, 300.54, False)]
    for p in m["periods"]:
        assert p["eue_mwh_per_year"] == pytest.approx(
            p["lole_hours_per_year"] * p["critical_load_mw"]
        )


def test_a_tie_goes_to_the_earliest_period():
    assert AV.worst_period({2030: 0.9, 2027: 0.9, 2035: 0.95}) == 2027
    assert AV.worst_period({2027: None, 2030: 0.9}) == 2030
    with pytest.raises(AV.MetricInputError, match="no period has"):
        AV.worst_period({2027: None})


def test_the_mix_verdict_is_the_worst_periods():
    # All periods' assets in one diagram gave 0.9861, which met 98 %.
    fig = M._availability(staged(), 0.98)
    assert fig["value"] == pytest.approx(0.965692, abs=1e-6)
    assert fig["meets_target"] is False
    assert fig["period"] == 2035 and len(fig["periods"]) == 3


def _without_load(n, period):
    n.loads_t.p_set.loc[period, "it_load"] = 0.0
    return n


def test_a_period_without_critical_load_is_listed_and_not_ranked():
    fig = M._availability(_without_load(staged(), 2035), 0.98)
    assert fig["period"] == 2030
    assert fig["periods"][-1]["availability"] is None
    assert fig["periods"][-1]["reason"] == AV.NO_LOAD_REASON


def test_no_period_with_critical_load_is_no_figure():
    n = staged()
    n.loads_t.p_set["it_load"] = 0.0
    fig = M._availability(n, 0.98)
    assert fig["value"] is None and "no load in any period" in fig["reason"]


def _unsupplied(n, *periods):
    """No grid import and no genset in ``periods``: the load has no supply."""
    n.links_t["eh_energization_mw"].loc[list(periods), "grid_import"] = 0.0
    n.generators.loc["genset_new_2035", "p_nom_opt"] = 0.0
    return n


def test_a_period_with_load_and_no_diagram_refuses_the_whole_figure():
    with pytest.raises(rbd.PeriodDiagramError) as exc:
        rbd.period_rbds(_unsupplied(staged(), 2030, 2035))
    assert list(exc.value.causes) == [2030, 2035]
    fig = M._availability(_unsupplied(staged(), 2030), 0.98)
    assert fig["value"] is None and "in 2030, nothing supplies" in fig["reason"]


def test_a_missed_goal_beside_a_gap_says_that_the_limit_was_counted():
    from services.study_chain.record import LIMITS_KEY

    n = _unsupplied(staged(), 2030)
    assert LIMITS_KEY not in M._availability(n, 0.98)
    n.links.loc["grid_import", "p_max_pu"] = 0.5
    fig = M._availability(n, 0.98)
    assert fig["value"] is None and fig["meets_target"] is False
    assert fig[LIMITS_KEY] is True


def test_the_all_periods_diagram_is_a_catalogue_never_a_figure():
    n = staged()
    m = rbd.template_rbd(n)
    assert {"genset_1", "genset_new_2035"} <= _names(m)
    with pytest.raises(AV.MetricInputError, match="every investment period"):
        system_metric(m)
    with pytest.raises(X.RamExchangeError, match="every investment period"):
        X.constraints_out(m, n.generators.index, 0.99, "r1")


def _flat_import(schedule=None, **link):
    n = flat()
    for col, v in link.items():
        n.links.loc["grid_import", col] = v
    if schedule is not None:
        n.links_t["eh_energization_mw"] = pd.DataFrame(
            {"grid_import": schedule}, index=n.snapshots
        )
    return n


@pytest.mark.parametrize(
    "read", [lambda n: rbd.period_rbds(n)["ALL"], rbd.template_rbd]
)
def test_a_flat_import_counts_no_more_than_it_is_energized_for(read):
    """E8-12: a 1 MW schedule reads as a 1 MW link, in the figure of the mix and
    in the whole table the FMECA reads."""

    def available(n):
        return rbd.availability(read(n).root)

    assert available(_flat_import()) == pytest.approx(0.997423, abs=1e-6)
    small = available(_flat_import(p_nom=1.0))
    assert small == pytest.approx(0.882368, abs=1e-6)
    assert available(_flat_import(1.0)) == small
    # The least hour of the schedule is what is firm; an hour without a value is free.
    hours = [float("nan"), 1.0] + [40.0] * (len(flat().snapshots) - 2)
    assert available(_flat_import(hours)) == small


def test_a_flat_import_the_solve_sized_above_its_schedule_counts_the_schedule():
    sized = {"p_nom_extendable": True, "p_nom": 0.0, "p_nom_opt": 40.0}
    eff = flat().links.at["grid_import", "efficiency"]
    for schedule, mw in ((None, 40.0), (5.0, 5.0), (60.0, 40.0)):
        (m,) = rbd.period_rbds(_flat_import(schedule, **sized)).values()
        assert _import_mw(m) == pytest.approx(mw * eff), schedule


def test_the_whole_table_of_a_flat_network_keeps_what_is_out_of_service():
    # The editors name members from it, with a schedule or without.
    for n in (flat(), _flat_import(1.0)):
        n.generators.loc["genset_1", "active"] = False
        assert "genset_1" in _names(rbd.template_rbd(n))
        assert "genset_1" not in _names(rbd.period_rbds(n)["ALL"])


# ── the RAM exchange ──────────────────────────────────────────────────────


def exchange(n, target=0.99):
    return X.constraints_out_by_period(n, rbd.period_rbds(n), target, "r1")


def test_the_floor_takes_the_largest_cover_and_the_largest_k_apart():
    floors = {
        2027: {"k": 3, "cover_mw": 30.0},
        2030: {"k": 1, "cover_mw": 55.0},
        2035: {"k": 3, "cover_mw": 55.0},
    }
    got = X._period_floor(
        {
            p: {"n_units": 4, "floor_mw": 60.0, "refused": None, **f}
            for p, f in floors.items()
        }
    )
    assert (got["k"], got["k_period"]) == (3, 2027)
    assert (got["cover_mw"], got["cover_period"]) == (55.0, 2030)


def test_the_exchange_carries_the_worst_period_and_each_values_period():
    ex = exchange(staged())
    kept = X.by_period(ex)
    assert ex["check"]["period"] == kept["period"] == 2035
    assert [p["period"] for p in kept["periods"]] == list(PERIODS)
    # A retired unit keeps the derate of the period it served in.
    assert set(ex["derates"]) == {
        *(f"genset_{k}" for k in range(1, 5)),
        "genset_new_2035",
        "grid_supply",
    }
    assert kept["derate_periods"]["genset_1"] == 2027
    assert kept["derate_periods"]["genset_new_2035"] == 2035
    assert kept["not_derated"] == []
    assert list(ex["derates"]) == sorted(ex["derates"])
    assert ex["floor"]["refused"] is None
    assert X.floor_row(ex["rows"])["value"] == ex["floor"]["cover_mw"]


@pytest.mark.parametrize(
    ("each", "period"), [((0.9, 0.7, 0.8), 2030), ((0.7, 0.7, 0.8), 2027)]
)
def test_a_derate_is_the_lowest_over_the_periods(monkeypatch, each, period):
    real = X.constraints_out
    lower = iter(each)

    def out(*a):
        ex = real(*a)
        return {**ex, "derates": {**ex["derates"], "grid_supply": next(lower)}}

    monkeypatch.setattr(X, "constraints_out", out)
    ex = exchange(staged())
    assert ex["derates"]["grid_supply"] == 0.7
    assert ex["derate_periods"]["grid_supply"] == period


def test_one_period_that_refuses_the_floor_refuses_it_for_all():
    # 2030 holds the grid supply alone: at 99.9 % it would have to be out.
    ex = exchange(staged(), 0.999)
    assert X.floor_row(ex["rows"]) is None and ex["floor"]["cover_mw"] is None
    assert list(ex["floor"]["refused_periods"]) == [2030]
    assert ex["floor"]["refused"].startswith("2030: ")


def test_a_unit_serving_only_without_critical_load_is_named():
    ex = exchange(_without_load(staged(), 2035))
    assert "genset_new_2035" not in ex["derates"]
    assert X.by_period(ex)["not_derated"] == ["genset_new_2035"]


def test_load_shedding_is_never_named_as_a_unit_without_a_derate():
    n = _without_load(staged(), 2035)
    n.add("Generator", "shed", bus="it_bus", carrier="load_shedding", p_nom=99.0)
    n.add("Generator", "unbuilt", bus="it_bus", p_nom=0.0)
    n.generators.loc[["shed", "unbuilt"], ["build_year", "lifetime"]] = [2035, 40]
    # Nor is a unit whose output follows a series: its nameplate credits nothing.
    n.add("Generator", "pv_2035", bus="it_bus", p_nom=9.0)
    n.generators.loc["pv_2035", ["build_year", "lifetime"]] = [2035, 40]
    n.generators_t.p_max_pu["pv_2035"] = 0.5
    models = rbd.period_rbds(n)
    assert rbd.undrawn_generators(n, models) == ["genset_new_2035"]


# ── a flat network is unchanged ───────────────────────────────────────────


def test_a_flat_network_keeps_every_byte():
    pins = json.loads(
        (
            pathlib.Path(__file__).parent / "fixtures/flat_availability_pins.json"
        ).read_text()
    )
    n = flat()
    assert M._availability(n, 0.999) == pins["mix"]
    ex = exchange(n, 0.999)
    assert ex == pins["ram"]
    assert X.by_period(ex) is None


# ── records written before ────────────────────────────────────────────────


def _ram_record(**kw):
    return R.build_record(
        "ram", status="done", ledger=None, records={}, network_fingerprint="fp", **kw
    )


def _ram_row(rec, staged):
    rows = R.evaluate({"ram": rec}, None, network_fingerprint="fp", staged=staged)
    return next(r for r in rows if r["stage"] == "ram")


def test_a_ram_record_of_all_periods_at_once_is_out_of_date():
    old = _ram_record()
    assert "by_period" not in old
    row = _ram_row(old, True)
    assert R.ALL_PERIODS_CODE in row["stale_because"]
    assert row["status"] == R.OUT_OF_DATE
    # The same record on a flat network, and a new one, carry no such mark.
    assert R.ALL_PERIODS_CODE not in _ram_row(old, False)["stale_because"]
    new = _ram_record(by_period=X.by_period(exchange(staged())))
    assert R.ALL_PERIODS_CODE not in _ram_row(new, True)["stale_because"]
    # Only the RAM stage reads the diagram.
    load = R.build_record(
        "load", status="done", ledger=None, records={}, network_fingerprint="fp"
    )
    rows = R.evaluate({"load": load}, None, network_fingerprint="fp", staged=True)
    row = next(r for r in rows if r["stage"] == "load")
    assert R.ALL_PERIODS_CODE not in row["stale_because"]
    assert R.validate(json.loads(json.dumps(new))) == new


@pytest.mark.parametrize(
    ("reason", "marked"),
    [("No firm floor is held: old verdict.", True), (R.RAM_NO_TARGET, False)],
)
def test_an_old_skip_read_from_all_periods_at_once_is_out_of_date(reason, marked):
    old = R.build_record(
        "ram",
        status=R.SKIPPED,
        reason=reason,
        ledger=None,
        records={},
        network_fingerprint="fp",
    )
    assert (R.ALL_PERIODS_CODE in _ram_row(old, True)["stale_because"]) is marked
    assert R.ALL_PERIODS_CODE not in _ram_row(old, False)["stale_because"]


@pytest.mark.parametrize(
    ("raw", "listed"),
    [({"periods": [{}]}, True), ({"periods": []}, False), ({"periods": 3}, False)],
)
def test_only_a_filled_list_lists_the_periods(raw, listed):
    assert R.lists_periods(raw) is listed


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"periods": []},
        {"periods": [{"period": 1}]},
        {"periods": [3]},
        {"periods": [{"availability": 1.0}]},
        3,
    ],
)
def test_a_malformed_by_period_is_refused(raw):
    with pytest.raises(R.StageRecordError):
        _ram_record(by_period=raw)


def test_a_mix_figure_of_all_periods_at_once_is_not_shown(monkeypatch):
    monkeypatch.setattr(
        OR,
        "bundle_figures",
        lambda forks: [{"cost": 1.0, "reason": None} for _ in forks],
    )

    def fork(fig, staged=True):
        net = {"staged": True} if staged else {}
        return {
            "state": {"network": net},
            "result": {"figures": {"availability": fig}},
        }

    old = {"value": 0.9861, "meets_target": True}
    new = {"value": 0.9628, "meets_target": False, "period": 2035, "periods": [{}]}
    a, b, c, d = OR.mix_figures(
        [
            fork(old),
            fork(new),
            fork(old, staged=False),
            fork({**old, "periods": None}),
        ]
    )
    assert d["availability"] == a["availability"]
    # Only an availability VALUE is out of date: a reason and CO2 stay.
    refused = fork({"value": None, "reason": "no diagram"})
    refused["result"]["figures"]["co2_t_per_yr"] = {"value": 5.0}
    (e,) = OR.mix_figures([refused])
    assert e["availability"]["reason"] == "no diagram"
    assert e["co2_t_per_yr"]["value"] == 5.0
    for state in (None, {}):
        (f,) = OR.mix_figures([{**fork(old), "state": state}])
        assert f["availability"]["value"] == 0.9861
    assert a["availability"] == {"value": None, "reason": M.ALL_PERIODS_FIGURE}
    # E8-12: a flat design with a schedule, stored before the schedule counted.
    counted = M._availability(_flat_import(1.0), 0.98)
    assert "connection_schedule" not in M._availability(flat(), 0.98)
    was = {"value": 0.994487, "meets_target": True}
    forks = [
        fork(was),
        fork(counted),
        fork(refused["result"]["figures"]["availability"]),
    ]
    for f in forks:
        f["state"] = {"network": {"scheduled": True}}
    forks[0]["result"]["figures"]["co2_t_per_yr"] = {"value": 5.0}
    g, h, i = OR.mix_figures(forks)
    assert g["co2_t_per_yr"]["value"] == 5.0
    assert g["availability"] == {"value": None, "reason": M.SCHEDULE_FIGURE}
    assert not g["meets_target"]
    assert h["availability"]["value"] == pytest.approx(0.882368, abs=1e-6)
    assert i["availability"]["reason"] == "no diagram"
    assert not a["meets_target"] and not a["judged_availability"]
    assert b["availability"]["value"] == 0.9628
    assert c["availability"]["value"] == 0.9861
