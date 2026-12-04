# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""DC chain 46: the DC load's power-quality emissions checked at the point of connection."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from gridspine.static import flicker as fl
from models.dc_hires_spec import HiresLoadSettings
from models.flex_archetypes import AiWorkloadSpec, DataCentreLoadSpec, DcPhase
from services import dc_hires_load as H
from services.adequacy import flicker_inputs as fi
from services.study_chain import basis as B
from services.study_chain import pq_check as Q

WEAK = {"sk_mva": 2000.0, "vn_kv": 132.0, "xr": 5.0}
STRONG = {"sk_mva": 10000.0, "vn_kv": 132.0, "xr": 5.0}


def _spec() -> DataCentreLoadSpec:
    return DataCentreLoadSpec(
        phases=[DcPhase(cod=date(2028, 1, 1), it_mw=40.0)],
        utilisation="ai_training",
        pue_at_design=1.25,
        redundancy="N+1",
        critical_share=0.8,
        curtailable_share=0.1,
        ai_workload=AiWorkloadSpec(),
    )


@pytest.fixture(scope="module")
def case():
    spec, settings = _spec(), HiresLoadSettings(seed=0, n_windows=2)
    run = H.generate_windows(
        spec, settings, snapshots=pd.date_range("2028-07-17", periods=48, freq="h")
    )
    return {
        "spec": spec,
        "windows": run.windows,
        "emissions": Q.template_emission_set(spec, settings.aux_share),
        "basis": B.default_basis(None, None),
        "tan_phi": spec.ai_workload.tan_phi_swing,
    }


def _check(case, poc=WEAK, basis=None, emissions=None, windows=None):
    return Q.check(
        case["emissions"] if emissions is None else emissions,
        case["windows"] if windows is None else windows,
        case["basis"] if basis is None else basis,
        poc,
        case["tan_phi"],
    )


def _rows(result) -> dict:
    return {r["id"]: r for r in result["rows"]}


def _window(p, dt=0.1):
    p = np.asarray(p, dtype=float)
    return SimpleNamespace(
        snapshot=pd.Timestamp("2028-07-18 12:00"),
        event="test",
        resolution_s=dt,
        facility_mw=p,
        focus_s=(0.0, len(p) * dt),
    )


# --- Acceptance: the template emission set gives a pass or fail per limit --------------------


def test_template_set_gives_a_verdict_per_limit(case):
    weak, strong = _rows(_check(case, WEAK)), _rows(_check(case, STRONG))
    assert set(weak) == {"thd", "u_h", "tdd", "i_h", "pst", "plt"}
    assert {r["verdict"] for r in weak.values()} <= {"pass", "fail"}
    assert {r["verdict"] for r in strong.values()} == {"pass"}
    # A weak grid sees the IT rectifiers' and drives' currents above IEEE 519's band.
    assert weak["tdd"]["verdict"] == "fail" and weak["thd"]["verdict"] == "pass"
    for r in weak.values():
        assert r["margin"] == pytest.approx(r["limit"] - r["value"])


def test_overall_verdict_and_worst_limit(case):
    weak, strong = _check(case, WEAK), _check(case, STRONG)
    assert weak["verdict"] == "fail" and strong["verdict"] == "pass"
    rel = {r["id"]: r["margin"] / r["limit"] for r in weak["rows"]}
    assert weak["worst"]["id"] == min(rel, key=rel.get)
    assert weak["worst"]["margin"] < 0


def test_record_limits_are_the_basis_and_the_rest_say_profile(case):
    rows = _rows(_check(case))
    c = case["basis"]["criteria"]
    assert rows["thd"]["limit"] == c["thd"]["value"]
    assert rows["pst"]["limit"] == c["pst"]["value"]
    for rid in ("u_h", "tdd", "i_h", "plt"):
        assert "not in the study basis" in rows[rid]["source"]


# --- Acceptance: a step from issue 06 gives the flicker screen's own Pst ---------------------


def test_issue_06_step_pst_matches_the_flicker_screen(case):
    result = _check(case, WEAK)
    u = result["flicker"]["worst"]
    assert u["changes"] > 0 and u["step_mw"] > 0
    screen = fl.flicker_table(
        pd.DataFrame(
            [{"unit": "x", "poc": "P", "step_mva": u["step_mva"],
              "changes_per_min": u["changes_per_min"]}]
        ),
        {"P": WEAK["sk_mva"]},
        fl.Limits(pst=0.8),
    ).units.iloc[0]
    assert _rows(result)["pst"]["value"] == pytest.approx(screen["pst"], rel=1e-12)
    d = 100.0 * u["step_mva"] / WEAK["sk_mva"]
    assert screen["pst"] == pytest.approx(fl.pst(d, u["changes_per_min"]), rel=1e-12)


def _by_hand(case, poc):
    """Pst per 10-min interval of each window, summed by hand (IEC 61000-3-3)."""
    k = fi.voltage_form_mva(1.0, case["tan_phi"], poc["xr"])
    band = Q.HYSTERESIS_D_PCT / 100.0 * poc["sk_mva"] / k
    out = []
    for w in case["windows"]:
        per = int(round(600.0 / w.resolution_s))
        n = len(w.facility_mw) // per
        ps = []
        for j in range(n):
            ch = fl.voltage_changes(w.facility_mw[j * per:(j + 1) * per], w.resolution_s, band)
            d = [100.0 * k * abs(dp) / poc["sk_mva"] for _, dp in ch]
            ps.append((sum(2.3 * x**3.2 for x in d) / 600.0) ** (1 / 3.2))
        out.append(ps)
    return out


def test_pst_is_the_worst_10_min_interval_by_hand(case):
    by_hand = _by_hand(case, WEAK)
    assert all(len(ps) == 6 for ps in by_hand)          # an hour is six intervals
    rows = _rows(_check(case, WEAK))
    assert rows["pst"]["value"] == pytest.approx(max(max(ps) for ps in by_hand), rel=1e-9)


def test_plt_is_the_cubic_mean_of_the_window_intervals(case):
    by_hand = _by_hand(case, WEAK)
    plt = max((sum(p**3 for p in ps) / len(ps)) ** (1 / 3) for ps in by_hand)
    rows = _rows(_check(case, WEAK))
    assert rows["plt"]["value"] == pytest.approx(plt, rel=1e-9)
    assert rows["plt"]["value"] <= rows["pst"]["value"]


# --- Acceptance: a limit tightened in the record flips the verdict ---------------------------


def test_a_tightened_thd_flips_the_verdict(case):
    thd = _rows(_check(case, STRONG))["thd"]["value"]
    tight = B.override(case["basis"], "thd", round(thd * 0.9, 6), "test: tighter")
    result = _check(case, STRONG, basis=tight)
    assert _rows(result)["thd"]["verdict"] == "fail"
    assert result["verdict"] == "fail"
    assert result["criteria_judged"]["thd"] != _check(case, STRONG)["criteria_judged"]["thd"]


def test_a_tightened_pst_flips_the_verdict(case):
    pst = _rows(_check(case, STRONG))["pst"]["value"]
    tight = B.override(case["basis"], "pst", pst * 0.9, "test: tighter")
    result = _check(case, STRONG, basis=tight)
    assert _rows(result)["pst"]["verdict"] == "fail"
    assert result["verdict"] == "fail"
    assert result["worst"]["id"] == "pst"


# --- Acceptance: defaults carry a source; unsupplied spectra are data gaps -------------------


def test_every_template_default_carries_a_source(case):
    em = case["emissions"]
    assert {e["unit"] for e in em} == {"ups_rectifiers", "cooling_drives", "auxiliary"}
    for e in em:
        assert "assumed" in e["source"] and e["rated_mva"] > 0
    total = sum(e["rated_mva"] for e in em) * Q.TEMPLATE_PF
    spec = case["spec"]
    assert total == pytest.approx(40.0 * (spec.pue_at_design + spec.ups_distribution_loss_share))


def test_unsupplied_inputs_are_listed_as_data_gaps(case):
    result = _check(case)
    gaps = {g["key"]: g for g in result["data_gaps"]}
    assert set(gaps) == {
        "pq:spectrum:ups_rectifiers", "pq:spectrum:cooling_drives",
        "pq:power_factor:ups_rectifiers", "pq:power_factor:cooling_drives",
        "pq:power_factor:auxiliary", "pq:i_l", "pq:hysteresis",
    }
    assert all(g["why"] for g in gaps.values())
    assert result["qualifier"] == "indicative (demo spectra)"


def test_vendor_spectra_and_a_stated_demand_drop_their_gaps(case):
    em = [dict(e, harmonic_spectrum="5: 1.0, 7: 0.5") for e in case["emissions"]]
    poc = {**STRONG, "i_l_mva": 60.0, "i_l_source": "test: stated demand"}
    result = _check(case, poc, emissions=em)
    keys = {g["key"] for g in result["data_gaps"]}
    assert not any(k.startswith("pq:spectrum") for k in keys) and "pq:i_l" not in keys
    assert result["qualifier"] is None
    assert result["poc"]["i_l_mva"] == 60.0
    assert "test: stated demand" in _rows(result)["tdd"]["note"]


def test_a_supplied_spectrum_is_not_a_gap(case):
    em = [dict(e) for e in case["emissions"]]
    em[0]["harmonic_spectrum"] = "5: 1.0, 7: 0.5"
    result = _check(case, emissions=em)
    assert "pq:spectrum:ups_rectifiers" not in {g["key"] for g in result["data_gaps"]}
    assert result["emissions"][0]["spectrum_source"] == "vendor"


def test_a_unit_without_an_input_is_a_gap_and_blocks_a_pass(case):
    em = [dict(e) for e in case["emissions"]] + [
        {"unit": "rack_dc", "rated_mva": 5.0, "harmonic_source": None, "source": "test"}
    ]
    result = _check(case, STRONG, emissions=em)
    assert "pq:spectrum:rack_dc" in {g["key"] for g in result["data_gaps"]}
    rows = _rows(result)
    assert rows["thd"]["verdict"] == rows["tdd"]["verdict"] == "unknown"
    assert result["verdict"] == "incomplete"


def test_missing_connection_data_are_gaps_and_unknown(case):
    result = _check(case, {})
    assert {"pq:sk_mva", "pq:vn_kv", "pq:xr"} <= {g["key"] for g in result["data_gaps"]}
    assert {r["verdict"] for r in result["rows"]} == {"unknown"}
    assert result["verdict"] == "incomplete"
    assert result["worst"] is None
    assert result["poc"]["xr"] == fi.DEFAULT_XR


def test_no_windows_is_a_gap_and_flicker_unknown(case):
    result = _check(case, STRONG, windows=[])
    assert "pq:windows" in {g["key"] for g in result["data_gaps"]}
    assert _rows(result)["pst"]["verdict"] == "unknown"
    # Every other limit passes: an unjudged one never leaves a pass.
    assert {r["verdict"] for r in result["rows"] if r["id"] not in ("pst", "plt")} == {"pass"}
    assert result["verdict"] == "incomplete"
    assert result["worst"]["id"] not in ("pst", "plt")


def test_changes_under_a_second_apart_need_a_flicker_meter_study(case):
    t = np.arange(0, 600.0, 0.1)
    fast = _window(30.0 + 15.0 * np.sign(np.sin(2 * np.pi * t / 1.0)))  # 2 changes a second
    result = _check(case, STRONG, windows=[fast])
    assert result["flicker"]["outside"][0]["counted_per_min"] > 60.0
    assert "pq:flicker_meter" in {g["key"] for g in result["data_gaps"]}
    assert _rows(result)["pst"]["verdict"] == "unknown"
    assert result["verdict"] == "incomplete"


def test_a_window_shorter_than_10_min_is_flagged_not_scaled(case):
    result = _check(case, STRONG, windows=[_window(np.full(5999, 30.0))])
    assert any(g["key"].startswith("pq:window:") for g in result["data_gaps"])
    assert _rows(result)["pst"]["value"] is None
    assert result["verdict"] == "incomplete"


def test_one_short_window_blocks_a_pass_beside_a_full_one(case):
    result = _check(case, STRONG, windows=[_window(np.full(6000, 30.0)), _window(np.full(10, 30.0))])
    assert _rows(result)["pst"]["value"] == 0.0
    assert _rows(result)["pst"]["verdict"] == "unknown"


def test_a_steady_window_has_no_flicker(case):
    result = _check(case, STRONG, windows=[_window(np.full(6000, 30.0))])
    assert _rows(result)["pst"]["value"] == 0.0
    assert _rows(result)["pst"]["verdict"] == "pass"


def test_bad_inputs_are_refused_by_name(case):
    with pytest.raises(Q.PqCheckError, match="empty"):
        _check(case, emissions=[])
    with pytest.raises(Q.PqCheckError, match="source"):
        _check(case, emissions=[{"unit": "a", "rated_mva": 1.0, "harmonic_source": "linear"}])
    with pytest.raises(Q.PqCheckError, match="tan phi"):
        Q.check(case["emissions"], [], case["basis"], STRONG, -1.0)
    with pytest.raises(Q.PqCheckError, match="auxiliary share"):
        Q.template_emission_set(case["spec"], 1.5)
    with pytest.raises(B.BasisError):
        _check(case, basis={"schema_version": 1})


def test_the_fingerprint_covers_every_limit_and_input(case, monkeypatch):
    from gridspine.templates import grid_codes

    base = _check(case, STRONG)["fingerprint"]
    assert _check(case, STRONG)["fingerprint"] == base
    assert _check(case, {**STRONG, "sk_mva": 9000.0})["fingerprint"] != base
    assert _check(case, {**STRONG, "i_l_mva": 50.0})["fingerprint"] != base
    em = [dict(e) for e in case["emissions"]]
    em[0]["harmonic_spectrum"] = "5: 1.0"
    assert _check(case, STRONG, emissions=em)["fingerprint"] != base
    tight = B.override(case["basis"], "pst", 0.7, "test")
    assert _check(case, STRONG, basis=tight)["fingerprint"] != base

    real = grid_codes.load_grid_code

    def plt_tighter(name):
        profile = real(name)
        return {**profile, "plt_limit": {**profile["plt_limit"], "value": 0.5}}

    monkeypatch.setattr(grid_codes, "load_grid_code", plt_tighter)
    assert _check(case, STRONG)["fingerprint"] != base


def test_nothing_is_written(case, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _check(case)
    assert list(tmp_path.iterdir()) == []
