"""
DC 12 slice 12b-2: control strategy R5's short-circuit rerun on a campus
(``campus_study.strength_rerun_campus`` / ``campus_rerun``) and DC 11's
fault state split out as ``_gc03_fault_net``. GK A plan conditions S1-S9
(issue 12).
"""

from __future__ import annotations

import copy
import hashlib
import pickle

import pandas as pd
import pytest

from gridspine.drivers import campus_study
from gridspine.drivers.campus_study import (
    RERUN_PERIODS_LINE,
    RerunUnavailable,
    campus_rerun,
    strength_rerun_campus,
)
from gridspine.ingest.campus import build_campus
from gridspine.schema.contracts import ContractError
from gridspine.static import control_strategy as gcs
from gridspine.static import strength_outages
from tests.gridspine.test_campus_planning_strength import (
    SK_MV1_WORST,
    SK_MV2,
    Z_G,
    Z_T,
    _spec,
    _strength,
    _v,
    sized,  # noqa: F401 - fixture
)

S_B1, S_B2, S_B3 = 40.0, 30.0, 10.0  # BESS ratings, MVA
#: B1 (MV2) credited at MV1 in MV1's worst case (one of its transformers out): k S_n Z_G / (Z_G + Z_T).
REMOTE_B1_AT_MV1 = S_B1 * Z_G / (Z_G + Z_T)
P_PV = 100.0  # MVA of the weak bus's GFL plant in the top-up case


def _bess(bus, s):
    return {
        "kind": "bess",
        "bus": bus,
        "p_mw": _v(s),
        "e_mwh": _v(2 * s),
        "s_mva": _v(s),
        "k_sc": _v(1.2),
        "rx_sc": _v(0.1),
    }


def _campus(**bess):
    spec = _spec(caps=())
    spec["campus"]["units"].update(
        {uid: _bess(bus, s) for uid, (bus, s) in bess.items()}
    )
    return build_campus(spec)


def _hourly(campus, periods=(2030,), off=()):
    """Every unit built in every period, except ``off`` ({period: unit ids not built})."""
    off = dict(off)
    return pd.DataFrame(
        [
            {
                "unit_id": u,
                "period": p,
                "hour": 0,
                "p_mw": -5.0 if campus.units.at[u, "kind"] == "load" else 1.0,
                "status": 0 if u in off.get(p, ()) else 1,
            }
            for p in periods
            for u in campus.units.index
        ]
    )


def _units(campus, pv_mva=None):
    out = []
    for uid, row in campus.units.iterrows():
        if row["kind"] not in gcs.SOURCE_KINDS:
            continue
        mva = float(row["s_mva"])
        if uid == "PV" and pv_mva is not None:
            mva = pv_mva
        out.append(
            gcs.Unit(
                id=str(uid),
                kind=row["kind"],
                bus=str(row["bus"]),
                mva=mva,
                k_gfm_min=1.0 if row["kind"] == "bess" else None,
            )
        )
    return out


def _rerun(campus, hourly=None, buses=("MV1", "MV2", "GRID")):
    return campus_rerun(
        campus,
        _hourly(campus) if hourly is None else hourly,
        _units(campus),
        list(buses),
    )


# --- S1: DC 11 unchanged by the split -----------------------------------------

#: sha256 of the tuple _gc03_strength returns on the hand campus, joined as text: the per-PoC table
#: and the groups table as CSV, the outage method and the notes. Computed on master commit
#: f331edbd28d0eed6678548bc916263e13882c31e (Merge pull request #2676), before _gc03_fault_net
#: was split out; strength_campus writes those two tables as its CSVs.
DC11_DIGEST = {
    False: "adb16ee22f6a82d60e887c141cdb46cd755a67e5ef7d45815bcf6586d2fc1c43",
    True: "450d663e2422c1d82911afa6d8860801ff93e7e41b730d657caff105fbf53675",
}


@pytest.mark.parametrize("extra_bus", [False, True])
def test_dc11_strength_is_byte_identical_to_master(extra_bus):
    per, groups, method, notes = _strength(_spec(extra_bus=extra_bus))
    text = (
        per.to_csv(index=False) + groups.to_csv(index=False) + method + "|".join(notes)
    )
    assert hashlib.sha256(text.encode()).hexdigest() == DC11_DIGEST[extra_bus]


# --- S2 and A12-3: the credit, from the right units only -------------------------


def test_with_no_gfm_the_rerun_is_dc11_s_fault_level_and_kept_gfl_sgens_add_nothing():
    """
    The wind GFL sgen at MV2 and the BESS beside it stay in service, uncredited: MV1's worst
    S_k'' is DC 11's (one of its two transformers out), MV2's its one-transformer value.
    """
    got = _rerun(_campus(B1=("MV2", S_B1)))[0]({})
    assert got["MV1"] == pytest.approx(SK_MV1_WORST, rel=1e-9)
    assert got["MV2"] == pytest.approx(SK_MV2, rel=1e-9)


def test_a_same_bus_gfm_unit_credits_k_times_its_rating():
    rerun = _rerun(_campus(B1=("MV2", S_B1)))[0]
    assert rerun({"B1": 1.0})["MV2"] - rerun({})["MV2"] == pytest.approx(S_B1, rel=1e-6)
    assert rerun({"B1": 1.5})["MV2"] - rerun({})["MV2"] == pytest.approx(
        1.5 * S_B1, rel=1e-6
    )


def test_a_remote_gfm_unit_credits_its_transfer_ratio_only():
    """
    B1 at MV2 credits MV1 through the grid node: |Z_fj / Z_ff| = Z_G / (Z_G + Z_T) in MV1's
    worst case (one of its transformers out), with the minimum case's grid and transformer
    impedances (the probe's c_max / c_min correction, GK A on #2685). The wind GFL sgen beside
    B1 adds nothing.
    """
    rerun = _rerun(_campus(B1=("MV2", S_B1)))[0]
    credit = rerun({"B1": 1.0})["MV1"] - rerun({})["MV1"]
    assert credit == pytest.approx(REMOTE_B1_AT_MV1, rel=1e-6)
    assert 0 < credit < S_B1


def test_an_in_service_uncredited_sgen_off_the_judged_buses_adds_nothing():
    """
    S2: with the rerun at MV1 and the PoC only, the wind GFL unit at MV2 is not judged and stays
    in service beside B1, uncredited; the fuel cell at the PoC is judged. MV1 reads DC 11's value
    plus B1's remote transfer alone: crediting every in-service sgen would add the wind unit's.
    """
    campus = _campus(B1=("MV2", S_B1))
    rerun, _ = _rerun(campus, buses=("MV1", "GRID"))
    assert rerun({})["MV1"] == pytest.approx(SK_MV1_WORST, rel=1e-9)
    assert rerun({"B1": 1.0})["MV1"] == pytest.approx(
        SK_MV1_WORST + REMOTE_B1_AT_MV1, rel=1e-6
    )


def test_an_uncredited_in_service_sgen_adds_exactly_zero(monkeypatch):
    """
    S2: the probe credits only the named GFM units. Crediting the wind unit too (the mutant
    'every in-service sgen') moves MV1, so the pin above would fail.
    """
    campus = _campus(B1=("MV2", S_B1))
    rerun = _rerun(campus)[0]
    base = rerun({"B1": 1.0})
    seen = []
    real = strength_outages.outage_fault_levels

    def spy(*a, **kw):
        seen.append(dict(kw["current_sources"]))
        return real(*a, **kw)

    monkeypatch.setattr(strength_outages, "outage_fault_levels", spy)
    again = _rerun(campus)[0]({"B1": 1.0})
    assert seen == [{"B1": 1.0}] and again == base
    assert _rerun(campus)[0]({"B1": 1.0, "WT": 1.0})["MV1"] > base["MV1"]


# --- S3: worst over the periods --------------------------------------------------


@pytest.mark.parametrize("unbuilt", [2030, 2040])
def test_a_gfm_unit_is_credited_only_in_the_periods_it_is_built(unbuilt):
    """
    The worst over the periods is the one without B1: MV2 reads its uncredited 336.5079 MVA
    whichever period lacks it (a max or a last-period mutant reads the credited one).
    """
    campus = _campus(B1=("MV2", S_B1))
    rerun, lines = _rerun(campus, _hourly(campus, (2030, 2040), {unbuilt: ("B1",)}))
    assert rerun({"B1": 1.0})["MV2"] == pytest.approx(336.5079, abs=1e-4)
    assert rerun({"B1": 1.0})["MV1"] == pytest.approx(SK_MV1_WORST, rel=1e-9)
    assert lines == [RERUN_PERIODS_LINE]


def test_built_in_both_periods_it_is_credited_and_one_period_names_no_period_line():
    campus = _campus(B1=("MV2", S_B1))
    two, lines2 = _rerun(campus, _hourly(campus, (2030, 2040)))
    one, lines1 = _rerun(campus)
    assert two({"B1": 1.0})["MV2"] == pytest.approx(336.5079 + S_B1, abs=1e-4)
    assert two({"B1": 1.0})["MV1"] == pytest.approx(
        SK_MV1_WORST + REMOTE_B1_AT_MV1, rel=1e-6
    )
    assert one({"B1": 1.0}) == two({"B1": 1.0})
    assert lines1 == [] and lines2 == [RERUN_PERIODS_LINE]


# --- S6: the top-up on the campus rerun -----------------------------------------


def test_the_top_up_stops_at_the_first_set_that_holds_with_any_gfm_unit_out():
    """
    MV1: S_k''worst 336.5079 MVA; P_GFL is the PV (110 MVA) and every MV1 BESS left GFL.
    B1 (40) alone: target 3.3 x (110 + 30) = 462 MVA, not met (376.5). B1 + B2: target 363 MVA,
    held with B1 out (366.5) and with B2 out (376.5), so the top-up stops; B3 (MV2) stays GFL.
    Reruns: none, B1, B1+B2, then B2 (B1 out); B1 alone is already known.
    """
    campus = _campus(B1=("MV1", S_B1), B2=("MV1", S_B2), B3=("MV2", S_B3))
    rerun, _ = _rerun(campus, buses=("MV1", "MV2", "GRID"))
    calls = []

    def counted(gfm):
        calls.append(sorted(gfm))
        return rerun(gfm)

    units = _units(campus, pv_mva=110.0)
    strength = {
        "MV1": gcs.BusStrength(SK_MV1_WORST, 0.0),
        "MV2": gcs.BusStrength(SK_MV2, 0.0),
        "GRID": gcs.BusStrength(1000.0, 0.0),
    }
    prop = gcs.propose(units, strength, poc="GRID", rerun=counted)
    modes = prop.rows.set_index("unit")["mode"]
    assert modes["B1"].startswith("gfm") and modes["B2"].startswith("gfm")
    assert not modes["B3"].startswith("gfm")
    assert prop.reachable
    assert calls == [[], ["B1"], ["B1", "B2"], ["B2"]]  # pinned (A12-5: bounded)


# --- S4 / S5: refusals and the fallback ------------------------------------------


def test_a_normally_open_tie_is_a_rerun_limitation():
    campus = _campus(B1=("MV2", S_B1))
    campus.tie_normally_open = True
    with pytest.raises(RerunUnavailable, match="normally open"):
        _rerun(campus)


def test_no_period_is_a_rerun_limitation():
    campus = _campus(B1=("MV2", S_B1))
    with pytest.raises(RerunUnavailable, match="no period"):
        _rerun(campus, _hourly(campus).iloc[0:0])


def test_a_changed_project_is_refused_not_a_limitation(sized, tmp_path):  # noqa: F811
    import json

    m = json.loads((sized / campus_study.CAMPUS_MANIFEST).read_text())
    with open(m["network_path"], "ab") as fh:
        fh.write(b"\0")
    with pytest.raises(ContractError) as exc:
        strength_rerun_campus(sized, [], ["X"])
    assert not isinstance(exc.value, RerunUnavailable)


# --- S7: nothing changed --------------------------------------------------------


def _digest(obj):
    return hashlib.sha256(pickle.dumps(obj)).hexdigest()


def test_the_campus_and_its_net_are_not_changed():
    campus = _campus(B1=("MV2", S_B1))
    before = (
        _digest(campus.units),
        _digest(campus.net.sgen),
        _digest(campus.net.bus),
        _digest(campus.net.trafo),
        _digest(campus.net.ext_grid),
    )
    keep = copy.deepcopy(campus.net.sgen)
    rerun, _ = _rerun(campus)
    rerun({"B1": 1.0})
    after = (
        _digest(campus.units),
        _digest(campus.net.sgen),
        _digest(campus.net.bus),
        _digest(campus.net.trafo),
        _digest(campus.net.ext_grid),
    )
    assert after == before
    pd.testing.assert_frame_equal(campus.net.sgen, keep)


def test_a_run_s_files_are_not_changed(sized):  # noqa: F811
    before = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sized.iterdir()
        if p.is_file()
    }
    campus = campus_study.load_run_campus(sized)
    units = _units(campus)
    buses = sorted({u.bus for u in units})
    rerun, lines = strength_rerun_campus(sized, units, buses)
    got = rerun({u.id: 1.0 for u in units if u.kind == "bess"})
    assert set(got) == set(buses) and all(v > 0 for v in got.values())
    assert lines == [RERUN_PERIODS_LINE]  # the sized run has two periods
    after = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sized.iterdir()
        if p.is_file()
    }
    assert after == before


def test_a_unit_the_net_does_not_carry_is_left_out_and_buses_are_read_once():
    """
    A unit with no sgen in the period's net (``here``) is neither judged nor credited; a bus
    named twice is read once.
    """
    campus = _campus(B1=("MV2", S_B1))
    ghost = gcs.Unit(id="GHOST", kind="pv", bus="MV1", mva=5.0)
    rerun, _ = campus_rerun(
        campus, _hourly(campus), [*_units(campus), ghost], ["MV1", "MV1", "MV2"]
    )
    base, _ = _rerun(campus, buses=("MV1", "MV2"))
    assert rerun({"B1": 1.0}) == base({"B1": 1.0})
