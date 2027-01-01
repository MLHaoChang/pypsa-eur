"""
A must-stay-on bus fed by one Link inside the hub loses supply whenever that
Link is out, whatever the hub's generation does (asset-investment walkthrough
2026-11-17, issue 02).

``hub_fleet_scope`` merges every bus on the hub side of the import Link into
one copper plate and samples import Links only, so the outages of an internal
feeder to an ``eh_critical`` bus were never drawn. On the Island Microgrid
template the study certified 0.0 h/yr while its own FMEA ranked the
hospital's only feeder first; the hand check was then 0.01 × 8,760 h = 87.6 h/yr.
"""

from __future__ import annotations

import queue
import threading

import numpy as np
import pandas as pd
import pypsa
import pytest

from models.energy_hub import AvailabilityTarget, default_off_grid_pack
from services.adequacy import eh_study as S
from services.adequacy import enough_draws
from services.solver_service import SolverConfig

HOURS = 168
VOLL = 150.0


def _pack(target_lole_h: float | None = 3.0):
    base = default_off_grid_pack()
    return base.model_copy(
        update={
            "availability": AvailabilityTarget(
                ens_cap_permyriad=2000.0,
                target_lole_h=target_lole_h,
                certification_metric="mc_lole",
            ),
            "levers": base.levers.model_copy(update={"storage_duration": False}),
            "mc_draws": 200,
        }
    )


def _hub_with_one_critical_feeder(*, feeder_rate: float = 0.01) -> pypsa.Network:
    """
    An island whose own fleet is never short (two firm, outage-free units of
    500 MW against 60 MW of load), with a must-stay-on bus reached only
    through ``crit_feeder`` (unavailability ``feeder_rate``, MTTR 8 h). The
    hub alone gives LOLE 0; every hour lost is a feeder hour.
    """
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.snapshot_weightings.loc[:, :] = 8760.0 / HOURS
    n.add("Carrier", "gas")
    n.add("Carrier", "AC")
    n.add("Bus", "grid", carrier="AC")
    n.add("Bus", "island", carrier="AC")
    n.add("Bus", "crit", carrier="AC")
    n.add("Load", "town", bus="island", p_set=50.0)
    n.add("Load", "hospital", bus="crit", p_set=10.0)
    for g in ("gen_a", "gen_b"):
        n.add(
            "Generator",
            g,
            bus="island",
            carrier="gas",
            p_nom=500.0,
            marginal_cost=10.0,
            outage_rate_value=1e-9,
            outage_rate_basis="EFORd",
            mttr_hours=1.0,
            start_failure_rate=0.0,
        )
    n.add(
        "Link",
        "import_poc",
        bus0="grid",
        bus1="island",
        p_nom=50.0,
        efficiency=1.0,
        carrier="AC",
    )
    n.add(
        "Link",
        "crit_feeder",
        bus0="island",
        bus1="crit",
        p_nom=20.0,
        efficiency=1.0,
        carrier="AC",
    )
    n.links["eh_role"] = ""
    n.links.at["import_poc", "eh_role"] = "grid_import"
    n.links["outage_rate_value"] = float("nan")
    n.links["mttr_hours"] = float("nan")
    n.links.at["crit_feeder", "outage_rate_value"] = feeder_rate
    n.links.at["crit_feeder", "mttr_hours"] = 8.0
    n.buses["eh_critical"] = False
    n.buses.at["crit", "eh_critical"] = True
    return n


def _run(n, pack):
    from services.pypsa_service import PyPSAService

    PyPSAService.set_network(n)
    return S.run_eh_study(
        n,
        pack,
        SolverConfig(voll=VOLL),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=("apply_pack", "ens_solve", "mc_certify", "assemble"),
    )


def test_outages_of_the_only_feeder_to_a_critical_bus_count_in_the_certified_lole():
    report = _run(_hub_with_one_critical_feeder(), _pack())
    sec = report.sections["certification"]
    # Hand check: 0.01 unavailability × 8,760 h = 87.6 h/yr the hospital is
    # cut off; the island itself never sheds.
    assert report.mc_lole_h == pytest.approx(87.6, rel=0.01), sec.note
    assert sec.payload["verdict"] == "fail", sec.note
    lo, hi = sec.payload["lole_ci"]
    assert lo == pytest.approx(87.6, rel=0.01)
    # EUE: 10 MW × 87.6 h = 876 MWh/yr from the feeder.
    assert sec.payload["eue_mwh"] == pytest.approx(876.0, rel=0.01)
    feeders = sec.payload["fleet_scope"]["critical_feeders"]
    assert [f["name"] for f in feeders] == ["crit_feeder"]
    assert feeders[0]["buses"] == ["crit"]
    assert feeders[0]["lole_h"] == pytest.approx(87.6, rel=0.01)


def _staged(n):
    """``n`` over 2030 (5 years) and 2035 (10 years), the same week in each."""
    flat = n.snapshots
    n.set_snapshots(
        pd.MultiIndex.from_tuples(
            [(p, t) for p in (2030, 2035) for t in flat], names=["period", "timestep"]
        )
    )
    n.investment_periods = [2030, 2035]
    n.investment_period_weightings["years"] = [5.0, 10.0]
    n.investment_period_weightings["objective"] = [5.0, 10.0]
    n.snapshot_weightings.loc[:, :] = 8760.0 / HOURS
    return n


def test_each_stage_of_a_staged_hub_carries_its_feeder_hours():
    # e2e 2026-12-22 microgrid 01: the total was right, every stage read 0.
    pay = (
        _run(_staged(_hub_with_one_critical_feeder()), _pack())
        .sections["certification"]
        .payload
    )
    stages = {int(k): v for k, v in pay["by_period"].items()}
    assert set(stages) == {2030, 2035}
    # Hand check: 0.01 × 8,760 h = 87.6 h/yr, over 5 and 10 years.
    assert stages[2030]["lole_hours"] == pytest.approx(438.0)
    assert stages[2035]["lole_hours"] == pytest.approx(876.0)
    assert stages[2030]["lole_ci"] == pytest.approx([438.0, 438.0])
    assert stages[2035]["lole_ci"] == pytest.approx([876.0, 876.0])
    assert pay["lole_h_per_horizon"] == pytest.approx(438.0 + 876.0)
    assert pay["lole_ci"][0] == pytest.approx(438.0 + 876.0)
    assert pay["lole_ci"][1] is None  # a missed goal has no upper end (E4-32)
    assert pay["lole_h_per_year"] == pytest.approx(87.6)
    assert sum(v["eue_mwh"] for v in stages.values()) == pytest.approx(pay["eue_mwh"])


def test_a_period_mismatch_is_not_established_not_a_crash(monkeypatch):
    from services.adequacy import mc

    run = mc.mc_adequacy

    def renamed(*args, **kwargs):
        res = run(*args, **kwargs)
        return {**res, "by_period": {"x": v for v in res["by_period"].values()}}

    monkeypatch.setattr(mc, "mc_adequacy", renamed)
    report = _run(_hub_with_one_critical_feeder(), _pack())
    sec = report.sections["certification"]
    assert sec.status == "not_established"
    assert "period x does not match" in sec.note
    assert report.mc_lole_h is None


def test_a_reliable_feeder_still_certifies():
    # 1e-5 × 8,760 h ≈ 0.09 h/yr: under the 3 h/yr goal, so the fix must
    # not turn every hub with an internal feeder into a miss.
    report = _run(_hub_with_one_critical_feeder(feeder_rate=1e-5), _pack())
    sec = report.sections["certification"]
    assert sec.payload["verdict"] == "pass", sec.note
    assert report.mc_lole_h == pytest.approx(0.0876, rel=0.02)


def test_a_second_feeder_in_parallel_needs_both_out():
    n = _hub_with_one_critical_feeder()
    n.add(
        "Link",
        "crit_feeder_2",
        bus0="island",
        bus1="crit",
        p_nom=20.0,
        efficiency=1.0,
        carrier="AC",
    )
    n.links.at["crit_feeder_2", "eh_role"] = ""
    n.links.at["crit_feeder_2", "outage_rate_value"] = 0.01
    n.links.at["crit_feeder_2", "mttr_hours"] = 8.0
    report = _run(n, _pack())
    # Independent: 0.01 × 0.01 × 8,760 h = 0.876 h/yr.
    assert report.mc_lole_h == pytest.approx(0.876, rel=0.01)
    names = sorted(
        f["name"]
        for f in report.sections["certification"].payload["fleet_scope"][
            "critical_feeders"
        ]
    )
    assert names == ["crit_feeder", "crit_feeder_2"]


def test_a_feeder_without_outage_data_bounds_every_loaded_hour():
    # GK R2: an unread rate is a risk not evaluated, taken as 1: as the only
    # path the bound is every loaded hour (8,760 h/yr), so the pass is
    # withheld; nothing is added (never a fail on the unread link alone).
    n = _hub_with_one_critical_feeder()
    n.links.at["crit_feeder", "outage_rate_value"] = float("nan")
    n.links.at["crit_feeder", "mttr_hours"] = float("nan")
    report = _run(n, _pack())
    assert report.mc_lole_h == pytest.approx(0.0, abs=1e-6)
    sec = report.sections["certification"]
    pay = sec.payload
    assert pay["verdict"] == "inconclusive", sec.note
    assert pay["confident"] is False
    [row] = pay["critical_feeders"]
    assert (row["name"], row["model"], row["upper_bound"]) == (
        "crit_feeder",
        "no_outage_data",
        True,
    )
    [pk] = pay["feeder_bound"]["pockets"]
    assert pk["bound_h_per_year"] == pytest.approx(8760.0, rel=1e-9)
    assert pk["no_data"] == ["crit_feeder"]
    assert pay["critical_pocket_bound_h_per_year"] == pytest.approx(8760.0)
    assert "Enter the outage data of “crit_feeder”" in sec.note
    note = pay["critical_feeder_note"]
    assert "crit_feeder" in note and "not known" in note
    assert "never failing" not in note and "only path" not in note


def test_a_no_data_feeder_beside_a_usable_one_bounds_by_the_usable_rate():
    # GK R2 probe: crit_feeder q = 0.5 beside a no-data crit_feeder_2 used to
    # pass on the copper plate. Now: 0.5 × 1 × 8,760 = 4,380 h/yr bound.
    n = _hub_with_one_critical_feeder(feeder_rate=0.5)
    n.add(
        "Link",
        "crit_feeder_2",
        bus0="island",
        bus1="crit",
        p_nom=20.0,
        efficiency=1.0,
        carrier="AC",
    )
    n.links.at["crit_feeder_2", "eh_role"] = ""
    report = _run(n, _pack())
    pay = report.sections["certification"].payload
    assert report.mc_lole_h == pytest.approx(0.0, abs=1e-6)
    assert pay["verdict"] == "inconclusive", report.sections["certification"].note
    assert [(f["name"], f["model"]) for f in pay["critical_feeders"]] == [
        ("crit_feeder", "unsampled"),
        ("crit_feeder_2", "no_outage_data"),
    ]
    [pk] = pay["feeder_bound"]["pockets"]
    assert pk["feeders"] == ["crit_feeder", "crit_feeder_2"]
    assert pk["bound_h_per_year"] == pytest.approx(4380.0, rel=1e-9)


def _mixed_paths(n):
    """GK R2': island -o1-> crit beside crit_feeder, and island -lk-> X -u2->
    Y -o2-> crit; o1, lk, o2 without data, u2 at q = 0.01, all two-way. lk
    matters only when crit_feeder, o1 and u2 are out together."""
    n.add("Bus", "X", carrier="AC")
    n.add("Bus", "Y", carrier="AC")
    for name, a, b in (
        ("o1", "island", "crit"),
        ("lk", "island", "X"),
        ("u2", "X", "Y"),
        ("o2", "Y", "crit"),
    ):
        n.add("Link", name, bus0=a, bus1=b, p_nom=20.0, p_min_pu=-1.0, carrier="AC")
        n.links.at[name, "eh_role"] = ""
        n.links.at[name, "outage_rate_value"] = float("nan")
        n.links.at[name, "mttr_hours"] = float("nan")
    n.links.at["u2", "outage_rate_value"] = 0.01
    n.links.at["u2", "mttr_hours"] = 8.0
    return n


def test_a_no_data_link_on_any_supply_path_is_taken_as_out():
    # GK R2': with q = 1 for o1, lk and o2, crit is cut off whenever
    # crit_feeder is out: 0.01 × 8,760 = 87.6 h/yr > 3 h/yr. The four fixed
    # cut sets left lk and o2 uncut (bound 0.876 h/yr, a pass).
    report = _run(_mixed_paths(_hub_with_one_critical_feeder()), _pack())
    sec = report.sections["certification"]
    pay = sec.payload
    assert pay["verdict"] == "inconclusive", sec.note
    assert pay["confident"] is False
    [pk] = pay["feeder_bound"]["pockets"]
    assert pk["bound_h_per_year"] == pytest.approx(87.6, rel=1e-9)
    assert pk["no_data"] == ["lk", "o1", "o2"]
    assert pay["critical_pocket_bound_h_per_year"] == pytest.approx(87.6)
    assert {"lk", "o2"} <= {f["name"] for f in pay["critical_feeders"]}
    assert "lk" in sec.note and "o2" in sec.note
    # lk is unread but not one of the pocket's feeders: its row still gets
    # the pocket's figure.
    assert "lk" not in pk["feeders"]
    lk = next(f for f in pay["critical_feeders"] if f["name"] == "lk")
    assert lk["lole_h"] == pytest.approx(87.6, rel=1e-9)


def test_a_usable_feeder_behind_an_unread_link_adds_no_redundancy():
    # GK R2'': island -lk-> X -u3-> crit beside crit_feeder; lk without data
    # (taken as out), u3 at q = 0.01. With lk out X has no supply, so u3 can
    # carry nothing: it is a factor 1, not 0.01. Bound 0.01 × 8,760 = 87.6
    # h/yr > 3 h/yr, inconclusive (counting u3 would give 0.876, a pass).
    n = _hub_with_one_critical_feeder()
    n.add("Bus", "X", carrier="AC")
    for name, a, b in (("lk", "island", "X"), ("u3", "X", "crit")):
        n.add("Link", name, bus0=a, bus1=b, p_nom=20.0, p_min_pu=-1.0, carrier="AC")
        n.links.at[name, "eh_role"] = ""
        n.links.at[name, "outage_rate_value"] = float("nan")
        n.links.at[name, "mttr_hours"] = float("nan")
    n.links.at["u3", "outage_rate_value"] = 0.01
    n.links.at["u3", "mttr_hours"] = 8.0
    report = _run(n, _pack())
    sec = report.sections["certification"]
    pay = sec.payload
    assert pay["verdict"] == "inconclusive", sec.note
    [pk] = pay["feeder_bound"]["pockets"]
    assert pk["bound_h_per_year"] == pytest.approx(87.6, rel=1e-9)
    assert pk["no_data"] == ["lk"]


def test_without_a_goal_confidence_is_not_stated():
    # GK R5: no target, no verdict: ``confident`` stays None, not False.
    report = _run(_hub_with_one_critical_feeder(), _pack(target_lole_h=None))
    pay = report.sections["certification"].payload
    assert pay["verdict"] is None and pay["confident"] is None


def test_a_parallel_line_is_redundancy_and_adds_nothing():
    n = _hub_with_one_critical_feeder()
    n.add("Line", "crit_cable", bus0="island", bus1="crit", x=0.1, r=0.01, s_nom=50.0)
    report = _run(n, _pack())
    pay = report.sections["certification"].payload
    assert report.mc_lole_h == pytest.approx(0.0, abs=1e-6)
    assert pay["critical_feeders"] == [] and pay["critical_feeder_note"] is None


def _with_backup(n):
    n.add(
        "Generator",
        "crit_backup",
        bus="crit",
        carrier="gas",
        p_nom=5.0,
        marginal_cost=50.0,
        outage_rate_value=1e-9,
        outage_rate_basis="EFORd",
        mttr_hours=1.0,
        start_failure_rate=0.0,
    )
    return n


def _with_must_take(n):
    # A must-take unit is netted into the residual, so the MC cannot tell
    # what it gives the pocket: the pocket stays bounded (DC COH 28).
    n.add(
        "Generator",
        "crit_pv",
        bus="crit",
        carrier="solar",
        p_nom=5.0,
        p_max_pu=pd.Series(
            ([0.0] * 12 + [0.5] * 12) * (HOURS // 24), index=n.snapshots
        ),
    )
    return n


def test_a_critical_bus_with_its_own_units_is_sampled_in_the_mc():
    # DC COH 28: the 5 MW backup cannot carry the 10 MW hospital, so it is
    # short whenever its feeder is out: 0.01 × 8,760 = 87.6 h/yr, drawn in
    # the MC (inside its CI), one measure, a "fail", no bound beside it.
    report = _run(_with_backup(_hub_with_one_critical_feeder()), _pack())
    pay = report.sections["certification"].payload
    [row] = pay["critical_feeders"]
    assert (row["model"], row["upper_bound"]) == ("sampled", False)
    lo, hi = pay["lole_ci"]
    assert 3.0 < lo / pay["horizon_years"] <= 87.6 and hi is None
    assert report.mc_lole_h == pytest.approx(87.6, rel=0.15)
    assert pay["verdict"] == "fail"
    assert pay["feeder_bound"] is None
    assert pay["critical_pocket_bound_h_per_year"] is None
    # UX (51): the note as the user reads it, sentences with no "; ".
    assert pay["critical_feeder_note"] == (
        "Must-stay-on feeders: sampled in the simulation for crit_feeder. "
        "While every feeder of a must-stay-on bus is out, the bus runs on its "
        "own units and storage. Each feeder fails at its own outage rate and "
        "repair time. The bus's shortfall is part of the expected value and "
        "its confidence interval."
    )
    assert row["reason"] == (
        "sampled in the simulation: while it is out, the must-stay-on bus "
        "runs on its own units and storage"
    )


def test_a_backup_able_to_carry_the_bus_clears_the_feeder_outage():
    n = _with_backup(_hub_with_one_critical_feeder())
    n.generators.at["crit_backup", "p_nom"] = 12.0
    report = _run(n, _pack())
    pay = report.sections["certification"].payload
    assert pay["critical_feeders"][0]["model"] == "sampled"
    assert report.mc_lole_h == pytest.approx(0.0, abs=1e-6)
    assert pay["verdict"] == "pass" and pay["feeder_bound"] is None


def _with_battery(n, *, role=None, p_nom=10.0, max_hours=1.0):
    n.add(
        "StorageUnit",
        "crit_battery",
        bus="crit",
        carrier="battery",
        p_nom=p_nom,
        max_hours=max_hours,
        efficiency_store=1.0,
        efficiency_dispatch=1.0,
    )
    if role is not None:
        n.storage_units["eh_bess_role"] = ""
        n.storage_units.at["crit_battery", "eh_bess_role"] = role
    return n


def test_a_battery_behind_the_feeder_rides_through_the_start_of_each_outage():
    # DC COH 28: a 12 MW / 48 MWh battery (derated by the pack to about
    # 11.8 MW / 47 MWh) carries the 10 MW hospital for the first four hours
    # of each feeder outage (mean 8 h), so the sampled figure sits well under
    # the 87.6 h/yr of the bare bus and under the same bus with a load-side
    # UPS (no hourly credit), and nothing is bounded. A 10 MW battery would
    # not do: derated, it leaves each hour 0.2 MW short.
    report = _run(
        _with_battery(_hub_with_one_critical_feeder(), p_nom=12.0, max_hours=4.0),
        _pack(),
    )
    pay = report.sections["certification"].payload
    assert pay["critical_feeders"][0]["model"] == "sampled"
    assert pay["feeder_bound"] is None
    # By hand: past 4 h into an outage of 8 h on average lie e^-0.5 = 61 % of its hours, 53 h/yr.
    assert 40.0 < report.mc_lole_h < 66.0
    ups = _run(
        _with_battery(
            _hub_with_one_critical_feeder(),
            role="load_side",
            p_nom=12.0,
            max_hours=4.0,
        ),
        _pack(),
    )
    assert report.mc_lole_h < ups.mc_lole_h


def test_a_load_side_ups_gives_the_bus_no_hourly_credit_and_keeps_it_composed():
    # Issue 07: a load-side battery's ride-through is sub-hourly; the MC
    # credits it nothing an hour, so behind its feeder it is the bare bus.
    # GK A E3: with nothing of its own an hour the pocket is not sampled;
    # it keeps the exact closed form (87.6 h/yr), no bound.
    report = _run(
        _with_battery(_hub_with_one_critical_feeder(), role="load_side"), _pack()
    )
    pay = report.sections["certification"].payload
    [row] = pay["critical_feeders"]
    assert (row["model"], row["upper_bound"]) == ("composed", False)
    assert pay["critical_pocket_lole_h_per_year"] == pytest.approx(87.6, rel=1e-9)
    assert pay["feeder_bound"] is None
    assert pay["verdict"] == "fail"


def test_a_load_side_ups_on_a_reliable_feeder_is_not_a_sampled_zero():
    # GK A E3: sampled, a rare outage would read 0 with a [0, 0] CI; the
    # closed form gives the feeder's 0.0876 h/yr exactly.
    from services.adequacy import critical_feeders as cf

    seen = []
    real = cf.mc_pocket_specs

    def spy(*a, **k):
        out = real(*a, **k)
        seen.append(out)
        return out

    import unittest.mock as um

    with um.patch.object(cf, "mc_pocket_specs", spy):
        report = _run(
            _with_battery(
                _hub_with_one_critical_feeder(feeder_rate=1e-5), role="load_side"
            ),
            _pack(),
        )
    pay = report.sections["certification"].payload
    [row] = pay["critical_feeders"]
    assert (row["model"], row["upper_bound"]) == ("composed", False)
    assert row["reason"] is None
    assert pay["critical_pocket_lole_h_per_year"] == pytest.approx(0.0876, rel=1e-6)
    assert seen and all(specs == () for specs in seen)


def test_a_chained_pocket_with_its_own_units_is_not_sampled():
    # GK A E1: a pocket reached only through a bus with no supply of its
    # own stays unsampled even with a backup unit of its own.
    n = _with_backup(_hub_with_one_critical_feeder(feeder_rate=1e-5))
    n.add("Bus", "mid", carrier="AC")
    n.links.at["crit_feeder", "bus0"] = "mid"
    n.add(
        "Link",
        "mid_feeder",
        bus0="island",
        bus1="mid",
        p_nom=20.0,
        efficiency=1.0,
        carrier="AC",
    )
    n.links.at["mid_feeder", "eh_role"] = ""
    n.links.at["mid_feeder", "outage_rate_value"] = 1e-5
    n.links.at["mid_feeder", "mttr_hours"] = 8.0
    report = _run(n, _pack())
    pay = report.sections["certification"].payload
    [row] = pay["critical_feeders"]
    assert (row["name"], row["chained"], row["model"]) == (
        "crit_feeder",
        True,
        "unsampled",
    )
    assert pay["verdict"] == "inconclusive"
    assert "sampled in the simulation" not in report.sections["certification"].note


def test_a_backed_up_bus_whose_feeder_has_no_outage_data_keeps_its_bound():
    # Issue 28: a pocket the study cannot resolve keeps today's wording.
    n = _with_backup(_hub_with_one_critical_feeder())
    n.links.at["crit_feeder", "outage_rate_value"] = float("nan")
    n.links.at["crit_feeder", "mttr_hours"] = float("nan")
    report = _run(n, _pack())
    sec = report.sections["certification"]
    pay = sec.payload
    [row] = pay["critical_feeders"]
    assert (row["model"], row["upper_bound"]) == ("no_outage_data", True)
    assert pay["verdict"] == "inconclusive"
    assert pay["feeder_bound"]["pockets"][0]["no_data"] == ["crit_feeder"]
    assert "Enter the outage data of “crit_feeder”" in sec.note


def test_the_staged_data_centre_samples_its_site_transformer():
    # Issue 28 on the template it came from: the IT bus behind its one
    # transformer is drawn in the two-area MC, so the LOLE row has one
    # measure and no unresolved bound beside it.
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "project_templates"))
    import eh_templates as T
    from models.energy_hub import default_weak_flexible_pack

    n = T.build_eh_datacenter_staged()
    n.generators["start_failure_rate"] = 0.0  # the transformer alone (E4-40)
    report = _run(n, default_weak_flexible_pack())
    pay = report.sections["certification"].payload
    assert pay["engine"] == "mc_zonal"
    rows = {r["name"]: r for r in pay["critical_feeders"]}
    assert rows["site_transformer"]["model"] == "sampled"
    assert pay["feeder_bound"] is None
    assert pay["critical_pocket_bound_h_per_year"] is None


def test_the_staged_transformer_drawn_alone_agrees_with_its_closed_form():
    # OUTAGE-DATA-1 (GK A O1): the staged data centre draws its transformer, here in
    # the good case of its assumed failure data (1/65 a year, 1,178.5 h).
    # With nothing behind it and a supply that never fails, the drawn hours
    # are the closed form 1/65 × 1,178.5 = 18.13 h/yr. A repair (1178.5 h) outlasts
    # a modelled week, so one draw resolves little: 40,000 draws hold about
    # 280 outages, a standard error near 6 %.
    import numpy as np
    from project_templates.eh_templates import build_eh_datacenter_staged
    from services.adequacy import mc

    n = build_eh_datacenter_staged()
    good = ["failures_per_year_good", "repair_hours_good"]
    failures, mttr = n.links.loc["site_transformer", good]
    q = failures * mttr / 8760.0
    hours = len(n.snapshots)
    weights = n.snapshot_weightings["generators"].to_numpy(dtype=float)
    years = n.snapshots.get_level_values(0)
    periods = tuple(
        (y, int(np.argmax(years == y)), int(np.argmax(years == y) + (years == y).sum()))
        for y in years.unique()
    )
    draws = 40_000
    pocket = mc.PocketSpec(
        name="it_bus",
        feeders=(("site_transformer", float(q), float(mttr)),),
        load=np.ones(hours),
        units=(),
        stores=(),
    )
    inputs = mc.MCInputs(
        units=(),
        residual=np.full(hours, -1.0),
        weights=weights,
        periods=periods,
        nyears=weights.sum() / 8760.0,
        pockets=(pocket,),
    )
    lole, _ = mc.simulate(inputs, draws=draws, seed=7)
    per_year = lole / inputs.nyears
    error = per_year.std(ddof=1) / draws**0.5
    assert error < 0.08 * per_year.mean()  # else the next line resolves nothing
    assert abs(per_year.mean() - 8760.0 * q) < 3.0 * error
    assert 8760.0 * q == pytest.approx(18.13, abs=5e-3)


def test_a_critical_bus_with_a_unit_the_mc_cannot_carry_is_bounded_not_composed():
    # GK A F6': the pocket's must-take unit is not simulated, so its composed
    # figure (units ignored) is an upper bound: 87.6 h/yr > 3 h/yr, so the
    # verdict is "inconclusive", never "fail", and nothing is added.
    report = _run(_with_must_take(_hub_with_one_critical_feeder()), _pack())
    pay = report.sections["certification"].payload
    note = report.sections["certification"].note
    [row] = pay["critical_feeders"]
    assert (row["name"], row["model"], row["upper_bound"]) == (
        "crit_feeder",
        "unsampled",
        True,
    )
    assert row["lole_h"] == pytest.approx(87.6, rel=0.01)
    assert report.mc_lole_h == pytest.approx(0.0, abs=1e-6)  # nothing added
    assert pay["verdict"] == "inconclusive", note
    assert pay["confident"] is False
    assert "crit" in note and "87.6 h/yr" in note
    assert "own units not counted" in note and "second feeder" in note
    assert "upper bound" in pay["critical_feeder_note"]
    [pk] = pay["feeder_bound"]["pockets"]
    assert pk["buses"] == ["crit"] and pk["bound_h_per_year"] == pytest.approx(
        87.6, rel=0.01
    )
    # GK R6: the two-area treatment is named as a way to clear it.
    assert "a lower outage rate on the feeder would settle it" in note


def _sun_never_fails(n):
    """The solar and wind generators with a typed rate of 0: without any failure data a goal is never reached."""
    sun = n.generators.index[
        n.generators["carrier"].str.contains("solar|pv|wind", case=False)
    ]
    assert len(sun)
    n.generators.loc[sun, "outage_rate_value"] = 0.0
    n.generators.loc[sun, "mttr_hours"] = 1.0
    return n


def test_a_bound_under_the_goal_does_not_block_a_pass():
    # 1e-5 × 8,760 ≈ 0.09 h/yr even with the backup ignored: under 3 h/yr.
    # Must-take solar keeps the feeder on its bound. Its profile includes its outages: solar without failure data
    # would leave the goal undecided by itself, as would a Store, which can give the hub any power (#3270).
    n = _with_must_take(_hub_with_one_critical_feeder(feeder_rate=1e-5))
    n.generators["p_max_pu_includes_outages"] = n.generators.index == "crit_pv"
    report = _run(n, _pack())
    pay = report.sections["certification"].payload
    assert pay["verdict"] == "pass", report.sections["certification"].note
    assert pay["critical_feeders"][0]["lole_h"] == pytest.approx(0.0876, rel=0.02)
    assert pay["confident"] is True and pay["feeder_bound"] is None
    # Next to a reached goal: the gas line both engines depend on is not simulated.
    [gas] = pay["not_counted"]
    assert "“gen_a” and “gen_b” at once" in gas


def test_solar_without_failure_data_leaves_the_goal_undecided_not_the_feeder():
    n = _with_must_take(_hub_with_one_critical_feeder(feeder_rate=1e-5))
    pay = _run(n, _pack()).sections["certification"].payload
    assert pay["verdict"] == "inconclusive" and pay["feeder_bound"] is None
    assert pay["no_failure_data"]["names"] == ["crit_pv"]
    assert pay["no_failure_data"]["holds"] is True


def test_the_bound_is_the_composed_figure_for_the_same_feeder():
    composed = _run(_hub_with_one_critical_feeder(), _pack())
    bounded = _run(_with_must_take(_hub_with_one_critical_feeder()), _pack())
    [c] = composed.sections["certification"].payload["critical_feeders"]
    [b] = bounded.sections["certification"].payload["critical_feeders"]
    assert (c["model"], b["model"]) == ("composed", "unsampled")
    assert b["lole_h"] == pytest.approx(c["lole_h"], rel=1e-9)
    assert b["eue_mwh"] == pytest.approx(c["eue_mwh"], rel=1e-9)


def test_a_chained_feeder_has_no_bound_and_withholds_a_pass():
    # island → mid (no supply) → crit: no closed-form bound, so a reliable
    # pair of feeders still cannot certify.
    n = _hub_with_one_critical_feeder(feeder_rate=1e-5)
    n.add("Bus", "mid", carrier="AC")
    n.links.at["crit_feeder", "bus0"] = "mid"
    n.add(
        "Link",
        "mid_feeder",
        bus0="island",
        bus1="mid",
        p_nom=20.0,
        efficiency=1.0,
        carrier="AC",
    )
    n.links.at["mid_feeder", "eh_role"] = ""
    n.links.at["mid_feeder", "outage_rate_value"] = 1e-5
    n.links.at["mid_feeder", "mttr_hours"] = 8.0
    report = _run(n, _pack())
    pay = report.sections["certification"].payload
    assert [(f["name"], f["chained"]) for f in pay["critical_feeders"]] == [
        ("crit_feeder", True)
    ]
    assert pay["verdict"] == "inconclusive"
    assert "crit_feeder" in report.sections["certification"].note


def _dc_pack(target_lole_h: float = 25.0):
    # The template's recommended pack. The hub alone is about 15 h/yr (CI
    # upper ≈ 21 h/yr) at these draws, so a 25 h/yr goal isolates the bound.
    from models.energy_hub import default_weak_flexible_pack

    base = default_weak_flexible_pack()
    return base.model_copy(
        update={
            "availability": AvailabilityTarget(
                ens_cap_permyriad=10.0,
                target_lole_h=target_lole_h,
                certification_metric="mc_lole",
            ),
            "levers": base.levers.model_copy(update={"storage_duration": False}),
            "mc_draws": 200,
        }
    )


def _former_machines(n):
    """The other machines at their former values: these tests are about the feeders, at any number of draws."""
    from tests._outage_data_before import PUBLISHED, with_former_outage_data

    return with_former_outage_data(n, links=PUBLISHED)


def _dc(rate=None):
    """The data centre whose generators always start: failed starts have tests of their own below."""
    from project_templates.eh_templates import build_eh_datacenter

    n = _former_machines(build_eh_datacenter())
    n.generators["start_failure_rate"] = 0.0
    if rate is not None:
        n.links.at["site_transformer", "outage_rate_value"] = rate
    return n


@pytest.mark.live_solve
def test_data_centre_transformer_outage_is_in_the_lole_and_fails_the_goal():
    # DC COH 28, OUTAGE-DATA-1: site_transformer λ = 1/65 a year, 1178.5 h,
    # so 18.1308 / 8778.1308 × 8,760 = 18.09 h/yr of IT bus outage. Its UPS
    # is sub-hourly, so the IT bus has nothing of its own an hour and keeps
    # the exact closed form (GK A E3); with the hub's ≈ 15 h/yr the expected
    # shortfall is over the 25 h/yr goal: a fail on one measure, not an
    # inconclusive beside a bound.
    report = _run(_dc(), _dc_pack())
    sec = report.sections["certification"]
    [row] = sec.payload["critical_feeders"]
    assert (row["name"], row["model"], row["upper_bound"]) == (
        "site_transformer",
        "composed",
        False,
    )
    # The template rounds the unavailability to 9 decimals (≈ 1e-5 h/yr).
    assert row["lole_h"] == pytest.approx(18.130769 / 8778.130769 * 8760, abs=1e-5)
    assert sec.payload["verdict"] == "fail", sec.note
    assert sec.payload["feeder_bound"] is None


@pytest.mark.live_solve
def test_a_data_centre_behind_a_rare_grid_outage_is_drawn_until_it_is_seen():
    n = _dc()
    # One transformer without a spare each: 18.09 h/yr on the site, 18.40 in the grid connection.
    data = {
        "site_transformer": (0.002065448, 1178.5),
        "grid_import": (0.002100973, 509.2),
    }
    for link, values in data.items():
        n.links.loc[link, ["outage_rate_value", "mttr_hours"]] = values
    sec = _run(n, _dc_pack()).sections["certification"]
    cert = sec.payload
    # The first 200 draws hold no outage of the connection: on their own they would pass 25 h/yr. The study draws
    # on until they hold enough of them (E4-32), and then finds both.
    assert cert["n_samples"] >= 3585
    assert cert["lole_h_per_year"] == pytest.approx(18.09 + 18.40, rel=0.1)
    assert cert["verdict"] == "fail" and cert["lole_ci"][0] > 25.0


@pytest.mark.live_solve
def test_data_centre_with_a_reliable_transformer_passes():
    # 1e-5 × 8,760 ≈ 0.09 h/yr: the hub's ≈ 21 h/yr stays under 25 h/yr.
    report = _run(_sun_never_fails(_dc(rate=1e-5)), _dc_pack())
    sec = report.sections["certification"]
    # GK A E3: composed, so the rare outage is its exact 0.0876 h/yr.
    assert sec.payload["critical_feeders"][0]["model"] == "composed"
    assert sec.payload["verdict"] == "pass", sec.note


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "outage, hours, verdict",
    [
        # As shipped (OUTAGE-DATA-1). Hand check: 1 km of cable and two
        # terminations, Σλr = 1.94835 h; 1.94835 / 8761.94835 × 8,760 = 1.948.
        # The first 200 runs show no moment with several gensets out; the
        # study draws on until it holds enough of them (E4-32), and they add
        # about 0.3 h: 0.23 to 0.41 over eight runs of 64,000 draws or more.
        # That stays under the goal.
        (None, 1.94835 / 8761.94835 * 8760, "pass"),
        # The control: the feeder as it was, 0.01 × 8,760 h = 87.6 h/yr.
        ((0.01, 8.0), 87.6, "fail"),
    ],
)
def test_island_microgrid_certifies_the_hospital_feeder(outage, hours, verdict):
    # The walkthrough's own case: Island Microgrid, its shipped 3 h/yr goal.
    from project_templates.eh_templates import build_eh_microgrid

    n = _sun_never_fails(_former_machines(build_eh_microgrid()))
    n.generators["start_failure_rate"] = 0.0  # the feeder alone (E4-40 below)
    if outage is not None:
        n.links.loc["hospital_feeder", ["outage_rate_value", "mttr_hours"]] = outage
    report = _run(n, _pack())
    sec = report.sections["certification"]
    # The island fleet adds little.
    assert sec.payload["verdict"] == verdict, sec.note
    if verdict == "pass":
        assert report.mc_lole_h - hours == pytest.approx(0.29, abs=0.2)
        years = sec.payload["horizon_years"]
        low, high = (x / years for x in sec.payload["lole_ci"])
        assert hours < low < report.mc_lole_h < high <= 3.0
        # Outages of several gensets at once are drawn, so no line stands for them.
        assert sec.payload["n_samples"] > 200 and "rare_outages" not in sec.payload
    else:
        assert report.mc_lole_h == pytest.approx(hours, rel=0.05), sec.note
    [row] = sec.payload["critical_feeders"]
    assert (row["name"], row["model"], row["buses"]) == (
        "hospital_feeder",
        "composed",
        ["hospital"],
    )
    assert row["lole_h"] == pytest.approx(hours, rel=1e-4)


@pytest.mark.live_solve
def test_island_microgrid_is_not_decided_where_its_generators_may_not_start():
    """E4-40: failed starts make the bad case worse. In the good case the feeder alone is out 1.95 h a year, and what outages
    of several units at once may add takes the range past the goal of 3 h. So no single asset's data decides, and the
    text names both."""
    from project_templates.eh_templates import build_eh_microgrid

    sec = _run(build_eh_microgrid(), _pack()).sections["certification"]
    pay = sec.payload
    assert pay["verdict"] == "inconclusive", sec.note
    assert pay["lole_ci"][0] < 3.0 * pay["horizon_years"] and pay["lole_ci"][1] is None
    said = pay["assumed_ranges"]
    assert said["good_case"]["lole_ci_h_per_year"][1] > 3.0
    assert (said["cause"], said["deciding"], said["text"]) == ("draws", [], None)
    assert "Several units rarely fail together" in sec.note
    assert "how often your generators fail to start" in sec.note
    assert said["notes"][0].startswith(
        "Of the 1.97 h a year in the good case, 1.95 h come from outages of “hospital_feeder” alone."
    )
    assert pay["worst_starts"]["lole_h_per_year"] > pay["lole_h_per_year"]


@pytest.mark.live_solve
@pytest.mark.parametrize("former, hours", [(True, 87.6), (False, 1.9479)])
def test_staged_island_microgrid_certifies_the_hospital_feeder_in_each_stage(
    former, hours
):
    # The audit's own case at the former 1 %: 1,576.8 h over the horizon, every stage at 0.0. And the published feeder
    # data, as in the test above.
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "project_templates"))
    import eh_staged_hubs
    import eh_templates

    from tests._outage_data_before import with_former_outage_data

    n = eh_staged_hubs.build_eh_microgrid_staged(eh_templates)
    n = with_former_outage_data(n) if former else _former_machines(n)
    n.generators["start_failure_rate"] = 0.0  # the feeder alone (E4-40)
    pay = _run(n, _pack()).sections["certification"].payload
    stages = {int(k): v["lole_hours"] for k, v in pay["by_period"].items()}
    # The hours a year over the stages' 3, 5 and 10 years.
    years = {2027: 3, 2030: 5, 2035: 10}
    feeder = {y: hours * k for y, k in years.items()}
    if former:
        assert stages == pytest.approx(feeder, rel=0.01)
    else:
        # Drawn on (E4-32), the outages of several gensets at once show too: under 0.1 h/yr.
        assert all(0 <= stages[y] - feeder[y] < 0.1 * years[y] for y in years)
    assert pay["lole_h_per_horizon"] == pytest.approx(sum(stages.values()))


def test_the_copper_plate_views_say_they_leave_the_feeder_out():
    # GK A F8: the loops and Expert's Monte Carlo read `loop_scope`.
    from services.adequacy.link_supply import assemble_fleet, loop_scope

    n = _hub_with_one_critical_feeder()
    notes = assemble_fleet(n, loop_scope(n)).fleet_notes
    assert any("crit_feeder" in x and "study's check does" in x for x in notes)
    m = _hub_with_one_critical_feeder()
    m.add("Line", "crit_cable", bus0="island", bus1="crit", x=0.1, s_nom=50.0)
    assert not any(
        "study's check does" in x for x in assemble_fleet(m, loop_scope(m)).fleet_notes
    )


def _assert_still_bounded(report):
    # Issue 28 / GK A C6: today's bound, wording and held verdict.
    pay = report.sections["certification"].payload
    [row] = pay["critical_feeders"]
    assert (row["model"], row["upper_bound"]) == ("unsampled", True)
    assert pay["verdict"] == "inconclusive" and pay["feeder_bound"] is not None
    assert "own units not counted" in report.sections["certification"].note


def test_a_plain_store_at_the_bus_keeps_the_pocket_bounded():
    n = _hub_with_one_critical_feeder()
    n.add("Store", "crit_store", bus="crit", e_nom=10.0)
    _assert_still_bounded(_run(n, _pack()))


def test_a_storage_unit_the_mc_does_not_count_keeps_the_pocket_bounded():
    # p_max_pu 0 in every hour: the MC does not count it, the network has it.
    n = _with_battery(_hub_with_one_critical_feeder())
    n.storage_units.at["crit_battery", "p_max_pu"] = 0.0
    n.storage_units.at["crit_battery", "p_min_pu"] = 0.0
    _assert_still_bounded(_run(n, _pack()))


def test_a_reliable_sampled_pocket_under_the_floor_is_never_a_pass(monkeypatch):
    # GK A B3: a feeder out 1e-6 of the time reads 0 with CI [0, 0]. A goal
    # below what one draw's outage counts ends undecided, with the draws it
    # would take (E4-32), never a pass or a miss.
    monkeypatch.setattr(enough_draws, "MAX_LOOP_DRAWS", 32_000)
    n = _with_battery(_hub_with_one_critical_feeder(feeder_rate=1e-6))
    report = _run(n, _pack(target_lole_h=1e-3))
    pay = report.sections["certification"].payload
    assert pay["critical_feeders"][0]["model"] == "sampled"
    assert pay["n_samples"] == 32_000
    assert pay["verdict"] == "inconclusive"
    assert pay["undecided"].startswith(
        "Reliability goal not decided: after 32,000 simulated draws, the most there are, it is not clear whether the goal is met. "
    )
    assert "the goal is 0.001 h/yr" in pay["undecided"]
    assert "More draws than the app can make would be needed." in pay["undecided"]


def test_composed_and_sampled_pockets_are_each_counted_once():
    # GK A B4: crit (5 MW backup, short whenever its feeder is out) is
    # sampled; crit2 (nothing of its own) is composed in closed form. The
    # closed-form add is crit2's 87.6 h/yr alone; the total is the union.
    n = _with_backup(_hub_with_one_critical_feeder())
    n.add("Bus", "crit2", carrier="AC", eh_critical=True)
    n.add("Load", "hospital2", bus="crit2", p_set=10.0)
    n.add(
        "Link",
        "crit2_feeder",
        bus0="island",
        bus1="crit2",
        p_nom=20.0,
        efficiency=1.0,
        carrier="AC",
    )
    for col, v in (("outage_rate_value", 0.01), ("mttr_hours", 8.0)):
        n.links.at["crit2_feeder", col] = n.links.at["crit_feeder", col]
    for col in ("outage_rate_basis", "eh_outage_rate_source"):
        if col in n.links.columns:
            n.links.at["crit2_feeder", col] = n.links.at["crit_feeder", col]
    report = _run(n, _pack())
    pay = report.sections["certification"].payload
    models = {r["name"]: r["model"] for r in pay["critical_feeders"]}
    assert models == {"crit_feeder": "sampled", "crit2_feeder": "composed"}
    assert pay["critical_pocket_lole_h_per_year"] == pytest.approx(87.6, rel=1e-9)
    union = 87.6 + 87.6 - 87.6 * 87.6 / 8760
    assert pay["lole_ci"][0] / pay["horizon_years"] <= union
    assert pay["lole_h_per_year"] == pytest.approx(union, rel=0.15)
    # GK A B2 / UX (51): the composed part says the CI covers only the
    # sampled feeders, in sentences with no "; ".
    assert pay["critical_feeder_note"] == (
        "Must-stay-on feeders: sampled in the simulation for crit_feeder. "
        "While every feeder of a must-stay-on bus is out, the bus runs on its "
        "own units and storage. Each feeder fails at its own outage rate and "
        "repair time. The bus's shortfall is part of the expected value and "
        "its confidence interval. Added in closed form for crit2_feeder: the "
        "loss of supply at a must-stay-on bus with no supply of its own is "
        "added to the expected shortfall, taking each feeder's outages as "
        "independent. Its expected hours are added to both ends of the "
        "simulated confidence interval, which covers only the sampled "
        "feeders. The interval does not cover the outage-rate inputs. The hub "
        "simulation still counts that bus's load as demand while it is cut "
        "off, so the hub's own shortfall is conservative in those hours."
    )


@pytest.mark.parametrize("case", ["composed", "reliable"])
def test_a_study_with_only_composed_pockets_is_unchanged(case, monkeypatch):
    # GK A B1: pockets with nothing of their own stay in closed form, so the
    # certification is the whole dict it was before DC COH 28 (pinned from
    # master 298c73bf).
    import json
    from pathlib import Path

    golden = json.loads(
        (
            Path(__file__).parent / "fixtures" / "dc_coh_28_composed_only.json"
        ).read_text()
    )[case]
    monkeypatch.setattr(enough_draws, "MAX_LOOP_DRAWS", 32_000)
    n = (
        _hub_with_one_critical_feeder()
        if case == "composed"
        else _hub_with_one_critical_feeder(feeder_rate=1e-5)
    )
    sec = _run(n, _pack()).sections["certification"]
    got = json.loads(
        json.dumps({"payload": sec.payload, "note": sec.note}, default=str)
    )
    # The step note (E4-03) is newer than the fixture: pinned here by value.
    assert got["payload"].pop("clock") == {
        "step_hours": [1.0],
        "stores_weight_hours": [pytest.approx(365 / 7)],
        "notes": [
            "Batteries and repairs run in steps of 1 h here. The solve counted each "
            "step as 52.1429 h for the batteries, so the two can differ."
        ],
    }
    # So is what the hours leave out.
    [gas] = got["payload"].pop("not_counted")
    assert "“gen_a” and “gen_b” at once" in gas
    # So is the line that names what was counted as one unit (E4-56).
    assert [
        (r["name"], r["mw"], r["units"]) for r in got["payload"].pop("one_unit")["rows"]
    ] == [("gen_a", 500.0, 1), ("gen_b", 500.0, 1)]
    # E4-32 draws until the goal is decided: its own keys, the draws and the range
    # that decides are pinned here; the floor's keys went.
    want, pay = golden["payload"], got["payload"]
    assert pay.pop("stopped") is False and pay.pop("limit_draws") == 32_000
    goal = pay.pop("goal")
    assert goal["verdict"] == {"composed": "miss", "reliable": "pass"}[case]
    assert goal["range_h"] == pay["lole_ci"]
    assert (want.pop("below_floor"), want.pop("min_draws")) == (False, None)
    draws = {"composed": 500, "reliable": 32_000}[case]
    assert pay["n_samples"] == draws
    assert pay["resolution_floor_h"] == pytest.approx(365 / 7 / draws)
    for key in ("n_samples", "resolution_floor_h"):
        pay[key] = want[key]
    if case == "composed":
        assert pay["lole_ci"][1] is None
        pay["lole_ci"][1] = pay["lole_ci"][0]
    # So is the line of an outage the draws hold too rarely: each unit's 1e-9
    # of the year, on the upper end alone. Everything else is as it was.
    rare = got["payload"].pop("rare_outages")
    assert {x["name"] for x in rare} == {"gen_a", "gen_b"}
    assert sum(x["upper_h_per_year"] for x in rare) < 2e-5
    for key in ("lole_ci", "eue_ci"):
        assert got["payload"][key][0] == golden["payload"][key][0]
        assert got["payload"][key][1] == pytest.approx(
            golden["payload"][key][1], abs=2e-3
        )
        got["payload"][key] = golden["payload"][key]
    # What a verdict on one period needs (E4-11). With one period there is no list
    # and no worst period, and the period's own figures are the plan's.
    assert got["payload"].pop("stages") is None
    assert got["payload"].pop("worst_stage") is None
    for label, row in got["payload"]["by_period"].items():
        assert row.pop("years") == pytest.approx(got["payload"]["horizon_years"])
        assert row.pop("resolution_floor_h") == pytest.approx(365 / 7 / draws)
        assert {x["name"] for x in row.pop("rare_outages")} == {"gen_a", "gen_b"}
        assert row.pop("drawn_lole_ci")[0] == row["lole_ci"][0]
        assert row.pop("event_h") > 0.0
        for key in ("lole_ci", "eue_ci"):
            pinned = golden["payload"]["by_period"][label][key]
            assert row[key] == pytest.approx(pinned, abs=2e-3)
            row[key] = pinned
    assert got == golden


def test_a_note_with_a_sampled_feeder_keeps_every_part_a_sentence():
    # UX (51): beside a sampled feeder the unsampled part is its own
    # sentence, capitalised, and nothing is chained with "; ".
    from services.adequacy.critical_feeders import certification_note

    note = certification_note(
        [
            {"name": "a", "model": "sampled", "buses": ["x"]},
            {
                "name": "b",
                "model": "unsampled",
                "buses": ["y"],
                "upper_bound": True,
                "lole_h": 4.0,
            },
        ]
    )
    assert "; " not in note
    assert (
        "its confidence interval. Not simulated for b: the must-stay-on bus it feeds"
    ) in note
    assert note.endswith(
        "bounded: b at most 4 h/yr (upper bound: y's own units not counted)."
    )


@pytest.mark.parametrize("chained", [False, True])
def test_mc_pocket_specs_never_samples_a_chained_feeder(chained):
    # GK A E1, on the function's own contract: the same pocket with a
    # backup the MC carries is sampled, unless its feeder row is chained.
    from types import SimpleNamespace

    import numpy as np

    from services.adequacy import critical_feeders as cf
    from services.adequacy.copt import CoptUnit

    n = _with_backup(_hub_with_one_critical_feeder())
    row = {
        "name": "crit_feeder",
        "model": "unsampled",
        "upper_bound": not chained,
        "chained": chained,
        "q": 0.01,
        "mttr_hours": 8.0,
        "lole_h": 87.6,
    }
    pocket = cf.Pocket(
        buses=["crit"],
        feeders=["crit_feeder"],
        u=0.01,
        load=np.full(len(n.snapshots), 10.0),
        bound=True,
        own_units=True,
        pocket_buses=["crit"],
    )
    unit = CoptUnit(name="crit_backup", capacity_mw=10.0, q=0.01, mttr_hours=8.0)
    inputs = SimpleNamespace(units=(unit,), storage=())
    specs = cf.mc_pocket_specs(n, [row], [pocket], inputs)
    if chained:
        assert specs == ()
        assert (row["model"], pocket.bound) == ("unsampled", True)
    else:
        [spec] = specs
        assert spec.units == ("crit_backup",)
        assert (row["model"], pocket.bound) == ("sampled", False)


def _generic_site(
    target_h, monkeypatch, *, second_feeder=True, most=16_000, start_failure_rate=0.0
):
    """The hospital's site on two feeders, each 0.005 unavailability and 72 h
    repair, certified against ``target_h``, with at most ``most`` draws to keep
    the test short."""
    from models.energy_hub import default_strong_grid_pack
    from project_templates import eh_site as site

    monkeypatch.setattr(enough_draws, "MAX_LOOP_DRAWS", most)
    base = default_strong_grid_pack()
    pack = base.model_copy(
        update={
            "availability": base.availability.model_copy(
                update={"target_lole_h": target_h, "certification_metric": "mc_lole"}
            ),
            "mc_draws": 200,
        }
    )
    n = _former_machines(
        site.build_eh_site(site.site_params({"site_type": "hospital"}))
    )
    # This template's engines had 3 % and 24 h, not the 5 % and 48 h of the other diesel engines.
    engines = n.generators.index[n.generators.carrier == "diesel"]
    n.generators.loc[engines, ["outage_rate_value", "mttr_hours"]] = (0.03, 24.0)
    if not second_feeder:
        n.remove("Link", "critical_feeder_2")
    n.generators["start_failure_rate"] = start_failure_rate
    return _run(_sun_never_fails(n), pack).sections["certification"].payload


def test_the_generic_site_template_certifies_on_its_two_feeders(monkeypatch):
    # DC COH 29 (EH29-FEEDER-1): the generic site's critical bus hangs on two
    # N-1 feeders. Hand check: both out together = 0.005**2 * 8760 = 0.22 h/yr,
    # independent (beta = 0 as the template ledger states), far under the 2 h/yr
    # goal, so the verdict is "pass". (With one feeder it read "fail" at ~43.8
    # h/yr, DC COH 28.) The first 200 draws hold no double outage; the study
    # draws on (E4-32), and what the draws still hold rarely is on the upper end.
    pay = _generic_site(2.0, monkeypatch, most=64_000)
    rows = {r["name"]: r["model"] for r in pay["critical_feeders"]}
    assert rows == {"critical_feeder": "sampled", "critical_feeder_2": "sampled"}
    assert pay["verdict"] == "pass"
    assert pay["feeder_bound"] is None
    assert pay["n_samples"] == 64_000
    lo, hi = (x / pay["horizon_years"] for x in pay["lole_ci"])
    assert lo < 0.219 < hi < 2.0
    assert [s["verdict"] for s in pay["stages"]] == ["pass"] * 3


def test_the_generic_sites_double_outage_withholds_a_pass_under_it(monkeypatch):
    # DC COH 29b (GK A C5): the same site against a 0.1 h/yr goal, under the
    # 0.22 h/yr of both feeders out together: never a pass.
    pay = _generic_site(0.1, monkeypatch)
    assert pay["lole_ci"][1] is None or (
        pay["lole_ci"][1] / pay["horizon_years"] > 0.219
    )
    assert pay["verdict"] != "pass"


def test_the_generic_site_is_not_certified_where_its_generators_may_not_start(
    monkeypatch,
):
    """E4-40: failures at a start that these draws hardly hold count on the upper end. Without them the goal holds at
    64,000 draws (above); with them it is still open there (0.28 h/yr, up to 3.1 in 2027), as at the 16,000 here."""
    pay = _generic_site(2.0, monkeypatch, start_failure_rate=float("nan"))
    assert pay["verdict"] == "inconclusive"
    assert pay["worst_starts"]["lole_h_per_year"] < 2.0
    assert any(x["kind"] == "failed starts" for x in pay["rare_outages"])
    # The draws alone would reach it. What decides is several units out at once, which failed starts keep from
    # being worked out exactly.
    held = pay["rare_outages_held"]
    assert held["names"] == ["several units at once"]
    assert "Your generators can also fail to start." in held["text"]
    assert "how often your generators fail to start" in held["text"]
    assert "undecided" not in pay
    [worst] = [s for s in pay["stages"] if s["period"] == "2030"]
    assert worst["lole_h_per_year"] < 2.0 < worst["lole_ci_h_per_year"][1]


def test_the_worst_starts_hold_the_hours_of_the_feeders_too():
    """E4-40: the hours of a bus with one feeder are added after the simulation, so to the one at the worst chance
    of a failed start as well. Without them its upper end was too low by all of them, and a goal could pass."""
    n = _hub_with_one_critical_feeder()
    n.generators["carrier"] = "gas"
    n.generators["start_failure_rate"] = float("nan")
    # A goal that holds: a missed one leaves the range without an upper end.
    pay = _run(n, _pack(200.0)).sections["certification"].payload
    assert pay["verdict"] == "pass"
    feeder = pay["critical_pocket_lole_h_per_year"]
    assert feeder > 1.0
    worst = pay["worst_starts"]
    assert worst["lole_h_per_year"] >= feeder
    assert pay["lole_ci"][1] >= worst["lole_hours"]


@pytest.mark.parametrize(
    "goal, verdict",
    [(14.7, "fail"), (19.5, "inconclusive"), (20.5, "inconclusive"), (24.0, "pass")],
)
def test_a_goal_between_the_usual_and_the_worst_starts_is_not_decided(goal, verdict):
    """Four hours of load each evening on one set, with repairs of 1 h: each failed start costs an hour. A goal of
    19.5 h was a pass when the feeder was left out at the worst chance of a failed start."""
    n = _hub_with_one_critical_feeder()
    n.generators["start_failure_rate"] = float("nan")
    n.generators["p_nom"] = [70.0, 1.0]
    evening = (np.arange(HOURS) % 24 >= 16) & (np.arange(HOURS) % 24 < 20)
    for load, mw in (("town", 50.0), ("hospital", 10.0)):
        n.loads_t.p_set[load] = np.where(evening, mw, 0.0)
    sec = _run(n, _pack(goal)).sections["certification"]
    pay = sec.payload
    assert pay["critical_pocket_lole_h_per_year"] == pytest.approx(14.6)
    for hours, chance in (
        (pay["lole_h_per_year"], 0.0094),
        (pay["worst_starts"]["lole_h_per_year"], 0.0188),
    ):
        assert hours == pytest.approx(14.6 + 365 * chance, rel=0.05)
    assert pay["verdict"] == verdict
    if verdict == "inconclusive":
        assert "not with the worst one measured" in sec.note


def test_the_generic_site_without_its_second_feeder_still_fails_certification(
    monkeypatch,
):
    # DC COH 29 (GK A F2), the negative control for the certifying test above:
    # the same site on ONE feeder is out ~43.8 h/yr, so the second feeder is
    # what turns "fail" into "pass".
    pay = _generic_site(2.0, monkeypatch, second_feeder=False)
    assert {r["name"] for r in pay["critical_feeders"]} == {"critical_feeder"}
    assert pay["verdict"] == "fail"
    assert 2.0 < pay["lole_ci"][0] / pay["horizon_years"] <= 43.8
    assert pay["lole_h_per_year"] == pytest.approx(43.8, rel=0.3)


def _run_stages(n, pack, stages):
    from services.pypsa_service import PyPSAService

    PyPSAService.set_network(n)
    return S.run_eh_study(
        n,
        pack,
        SolverConfig(voll=VOLL),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=stages,
    )


def test_a_feeder_drawn_too_rarely_keeps_its_closed_form_in_the_range(monkeypatch):
    # 2,000 draws, the most here, hold about nine of its outages: more than none, fewer than ten. The simulation's own upper end is
    # 1.49 h/yr, under the goal of 3; with the feeder's 1.752 h/yr on it there is no pass.
    from services.adequacy import critical_feeders as cf
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(enough_draws, "MAX_LOOP_DRAWS", 2_000)
    n = _with_backup(_hub_with_one_critical_feeder(feeder_rate=2e-4))
    PyPSAService.set_network(n)
    report = S.run_eh_study(
        n,
        _pack(),
        SolverConfig(voll=VOLL),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=("apply_pack", "ens_solve", "mc_certify", "assemble"),
        mc_seed=3,
    )
    pay = report.sections["certification"].payload
    [row] = pay["critical_feeders"]
    assert row["method"] == cf.RARELY_DRAWN_METHOD
    assert 0.0 < pay["lole_h_per_year"] < 3.0 < pay["lole_ci"][1]
    assert pay["verdict"] == "inconclusive"


def test_a_rare_outage_with_its_own_line_is_in_the_range_once(monkeypatch):
    """By hand: units of 60 MW and a grid of 1 MW at the hub; the town needs 50 MW in the first half and 70 in the second. A unit of
    30 MW behind the feeder runs in the second half only, beside the hospital's 10 MW. So all is well with the feeder
    in. With it out (1e-5 of the time) the hospital is short in the first half, the hub in the second: 0.0876 h/yr
    together. The line holds it all, and the closed form as well (it gives the unit no credit): 0.1752 would be twice."""
    monkeypatch.setattr(enough_draws, "MAX_LOOP_DRAWS", 500)  # none holds the outage
    n = _with_backup(_hub_with_one_critical_feeder(feeder_rate=1e-5))
    second = (np.arange(HOURS) >= HOURS // 2).astype(float)
    n.generators.loc[["gen_a", "gen_b", "crit_backup"], "p_nom"] = 30.0
    n.links.loc["import_poc", "p_nom"] = 1.0
    n.links.loc["crit_feeder", ["p_nom", "p_min_pu"]] = 30.0, -1.0
    n.generators_t.p_max_pu["crit_backup"] = second
    n.loads_t.p_set["town"] = 50.0 + 20.0 * second
    stages = ("apply_pack", "ens_solve", "mc_certify", "assemble")
    pay = _run_stages(n, _pack(), stages).sections["certification"].payload
    assert pay["lole_h_per_year"] == 0.0
    lines = {x["name"]: x["upper_h_per_year"] for x in pay["rare_outages"]}
    feeder = lines.pop("crit_feeder")
    assert feeder == pytest.approx(0.0876, rel=0.1)
    hi = pay["lole_ci"][1] / pay["horizon_years"]
    assert hi == pytest.approx(feeder + sum(lines.values()), abs=1e-6)


def test_the_line_of_one_feeder_does_not_stand_for_both(monkeypatch):
    """By hand: two feeders of 20 MW, each out 0.4 % of the time; a unit of 5 MW beside 10 MW of load. With both out
    the bus is short, 0.004^2 x 8,760 = 0.14 h/yr. Only the first sends power back, so it has a line and both together
    have none: what the bus lacks then has to stay in the range. This seed draws no such
    hour, and the line of the first feeder alone is 0.096 h/yr: a pass for a goal of 0.13."""
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(enough_draws, "MAX_LOOP_DRAWS", 500)
    n = _with_backup(_hub_with_one_critical_feeder(feeder_rate=0.004))
    n.add(
        "Link",
        "feeder_2",
        bus0="island",
        bus1="crit",
        p_nom=20.0,
        carrier="AC",
        eh_role="",
        outage_rate_value=0.004,
        mttr_hours=3000.0,
    )
    n.links.loc["crit_feeder", ["p_min_pu", "mttr_hours"]] = -1.0, 3000.0
    PyPSAService.set_network(n)
    report = S.run_eh_study(
        n,
        _pack(0.13).model_copy(update={"mc_draws": 500}),
        SolverConfig(voll=VOLL),
        lock=PyPSAService.get_lock(),
        stop_event=threading.Event(),
        log_queue=queue.SimpleQueue(),
        stages=("apply_pack", "ens_solve", "mc_certify", "assemble"),
        mc_seed=2,
    )
    pay = report.sections["certification"].payload
    assert pay["lole_h_per_year"] == 0.0
    assert pay["lole_ci"][1] / pay["horizon_years"] >= 0.004**2 * 8760
    assert pay["verdict"] != "pass"


def test_certification_leaves_the_fmea_records_feeder_rows_as_they_were():
    # DC COH 29b (GK A M1): ``bound_undrawn`` names the method on the
    # certification's own copies of the feeder rows, never on the cached
    # plan that fmea_top later records as ``class_a.fleet_scope``.
    def rows(stages):
        report = _run_stages(
            _with_backup(_hub_with_one_critical_feeder(feeder_rate=1e-5)),
            _pack(),
            stages,
        )
        fs = report.sections["fmea_top"].payload["class_a"]["fleet_scope"]
        return fs["critical_feeders"], report

    without, _ = rows(("apply_pack", "ens_solve", "fmea_top", "assemble"))
    with_mc, report = rows(
        ("apply_pack", "ens_solve", "mc_certify", "fmea_top", "assemble")
    )
    assert with_mc == without
    assert {k for r in with_mc for k in r} == {
        "buses", "chained", "eue_mwh", "feeders", "lole_h", "model",
        "mttr_hours", "name", "no_data_feeders", "own_units", "pocket_buses",
        "pocket_unavailability", "q", "reason", "upper_bound",
    }  # fmt: skip
    # The certification's own rows do name it.
    cert = report.sections["certification"].payload["critical_feeders"]
    assert [r["name"] for r in cert] == [r["name"] for r in with_mc] != []
    assert all("method" in r for r in cert)
