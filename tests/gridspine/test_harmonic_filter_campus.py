"""
The harmonic filter design of a campus run (DC template review 08): the
four CSVs, the candidate buses and the chosen set in the reactive balance.
"""

import pandas as pd
import pytest

from gridspine.drivers.campus_study import (
    BALANCE_COLUMNS,
    BALANCE_NOT_SIZED,
    HARMONIC_FILTER_BRANCHES_CSV,
    HARMONIC_FILTER_CSV,
    HARMONIC_FILTER_ENVELOPE_CSV,
    HARMONIC_FILTER_SCAN_CSV,
    harmonic_filter_campus,
    load_run_campus,
    rank_campus,
)
from gridspine.schema.contracts import ContractError
from gridspine.static import harmonic_filter as hf
from gridspine.static.campus_reactive import ReactiveRequirement, reactive_need
from tests.gridspine.test_harmonics_campus import _hub, _run

#: ``reactive_need(...).q0_mvar`` of the fixture's first hour on master (before ``fixed_shunts``).
PLAIN_Q0 = 15.273229190991174


def test_the_run_writes_the_design_and_chooses_a_bank(tmp_path):
    run, _ = _run(tmp_path, _hub(rated=(15.0, 5.0)))
    d = harmonic_filter_campus(run)
    rows = pd.read_csv(run / HARMONIC_FILTER_CSV)
    assert list(rows.columns) == [*hf.COLUMNS, *BALANCE_COLUMNS] and len(rows) == len(
        d.rows
    )
    assert set(rows["bus"]) == {"GRID", "MV"}  # the PCC and the compensation bus
    chosen = rows[rows["verdict"] == "chosen"]
    assert len(chosen) == 1
    c = chosen.iloc[0]
    assert c["tdd_before_pct"] > c["tdd_limit_pct"] >= c["tdd_pct"]
    assert c["balance_note"] == BALANCE_NOT_SIZED and pd.isna(c["q_cap_with_mvar"])
    assert (rows.loc[rows["verdict"] != "chosen", "balance_note"]).isna().all()
    branches = pd.read_csv(run / HARMONIC_FILTER_BRANCHES_CSV)
    assert list(branches.columns) == list(hf.BRANCH_COLUMNS) and set(
        branches["candidate"]
    ) == set(rows["candidate"])
    scan = pd.read_csv(run / HARMONIC_FILTER_SCAN_CSV)
    assert list(scan.columns) == list(hf.SCAN_COLUMNS)
    n_max = int(rows["branches"].max())
    assert set(scan["corner"]) == {
        lb for n in range(1, n_max + 1) for _, _, lb in hf.branch_corners(n)
    }
    env = pd.read_csv(run / HARMONIC_FILTER_ENVELOPE_CSV)
    assert list(env["h"]) == list(range(1, 51))


def test_a_passing_campus_writes_one_status_row(tmp_path):
    run, _ = _run(tmp_path, _hub(sk=1e5, rated=(1.0, 1.0)))
    harmonic_filter_campus(run)
    rows = pd.read_csv(run / HARMONIC_FILTER_CSV)
    assert list(rows["verdict"]) == [hf.NO_FILTER_NEEDED]
    for name in (
        HARMONIC_FILTER_BRANCHES_CSV,
        HARMONIC_FILTER_SCAN_CSV,
        HARMONIC_FILTER_ENVELOPE_CSV,
    ):
        assert pd.read_csv(run / name).empty


def test_the_chosen_mvar_enters_the_reactive_balance_of_the_sized_hours(tmp_path):
    run, _ = _run(tmp_path, _hub(rated=(15.0, 5.0)))
    rank_campus(run, k=1)
    c = harmonic_filter_campus(run).rows.set_index("verdict").loc["chosen"]
    assert c["balance_note"].startswith("residual compensation over")
    # an always-in capacitor shifts the need toward inductive: never more capacitive, never less inductive
    assert 0.0 <= c["q_cap_with_mvar"] <= c["q_cap_without_mvar"]
    assert c["q_ind_with_mvar"] <= c["q_ind_without_mvar"] <= 0.0


def test_a_fixed_shunt_is_counted_and_none_changes_nothing(tmp_path):
    from gridspine.drivers.campus_study import campus_tables

    run, _ = _run(tmp_path, _hub(rated=(15.0, 5.0)))
    campus = load_run_campus(run)
    hourly, _ = campus_tables(run)
    rows = hourly[
        (hourly["period"] == hourly["period"].iloc[0])
        & (hourly["hour"] == hourly["hour"].iloc[0])
    ]
    req = ReactiveRequirement(q_limit_mvar=1e6, clause="test", source="assumed")
    plain = reactive_need(campus, rows, req)
    same = reactive_need(campus, rows, req, fixed_shunts=())
    assert same == plain and plain.compliant_without
    assert plain.q0_mvar == pytest.approx(
        PLAIN_Q0, rel=1e-6
    )  # master's value on this fixture
    five = reactive_need(campus, rows, req, fixed_shunts=(("MV", 5.0),))
    # 5 Mvar at 1 pu less the transformer's change in losses: the PCC imports about 5 Mvar less
    assert plain.q0_mvar - five.q0_mvar == pytest.approx(5.0, rel=0.1)
    with pytest.raises(ContractError, match="unknown bus 'nowhere'"):
        reactive_need(campus, rows, req, fixed_shunts=(("nowhere", 5.0),))


# --- mutant kills (GK A H4) on the driver -----------------------------------


def test_no_transformer_in_service_gives_no_impedance():
    import pandapower as pp

    from gridspine.drivers.campus_study import _trafo_z

    net = pp.create_empty_network()
    hv, lv = pp.create_bus(net, vn_kv=132.0), pp.create_bus(net, vn_kv=33.0)
    assert _trafo_z(net, hv, lv) is None


def test_a_missing_compensation_bus_is_refused(tmp_path, monkeypatch):
    import gridspine.static.campus_reactive as cr

    run, _ = _run(tmp_path, _hub(rated=(15.0, 5.0)))
    monkeypatch.setattr(cr, "compensation_bus", lambda campus: "nowhere")
    with pytest.raises(ContractError, match="'nowhere' is not in the campus network"):
        harmonic_filter_campus(str(run))


def test_a_code_clearance_adds_no_note_and_no_converged_hour_leaves_no_balance(
    tmp_path, monkeypatch
):
    import dataclasses

    import gridspine.drivers.campus_study as cs
    import gridspine.static.harmonic_scan as hs

    run, _ = _run(tmp_path, _hub(rated=(15.0, 5.0)))
    rank_campus(run, k=1)
    monkeypatch.setattr(
        hs, "clearance_from_profile", lambda code: (0.5, [{"source": "code"}])
    )
    real = cs.reactive_need
    monkeypatch.setattr(
        cs,
        "reactive_need",
        lambda *a, **k: dataclasses.replace(real(*a, **k), converged=False),
    )
    d = harmonic_filter_campus(str(run))
    c = d.rows.set_index("verdict").loc["chosen"]
    assert c["balance_note"].startswith("reactive balance not evaluated")
    assert pd.isna(c["q_cap_with_mvar"])
    assert not d.envelope["note"].astype(str).str.contains("not the grid code").any()


def test_the_transformer_impedance_by_hand():
    # 50 MVA, vk 12 %, vkr 0.5 %, 33 kV side: base 33^2 / 50 = 21.78 ohm, Z 2.6136, R 0.1089,
    # X = sqrt(Z^2 - R^2); two in parallel halve it, one out of service is left out
    import math

    import pandapower as pp

    from gridspine.drivers.campus_study import _trafo_z

    net = pp.create_empty_network()
    hv, lv = pp.create_bus(net, vn_kv=132.0), pp.create_bus(net, vn_kv=33.0)
    kw = dict(sn_mva=50.0, vn_hv_kv=132.0, vn_lv_kv=33.0, vkr_percent=0.5)
    kw |= dict(vk_percent=12.0, pfe_kw=0.0, i0_percent=0.0)
    pp.create_transformer_from_parameters(net, hv, lv, **kw)
    r, x = _trafo_z(net, hv, lv)
    assert r == pytest.approx(0.1089, rel=1e-12)
    assert x == pytest.approx(math.sqrt(2.6136**2 - 0.1089**2), rel=1e-12)
    pp.create_transformer_from_parameters(net, hv, lv, **kw)
    pp.create_transformer_from_parameters(net, hv, lv, in_service=False, **kw)
    assert _trafo_z(net, hv, lv) == pytest.approx((r / 2, x / 2), rel=1e-12)
