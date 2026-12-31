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
    harmonic = ("thd", "u_h", "tdd", "i_h")
    assert {weak[i]["verdict"] for i in harmonic} <= {"pass", "fail"}
    assert {r["verdict"] for r in strong.values()} == {"pass"}
    # A weak grid sees the IT rectifiers' and drives' currents above IEEE 519's band.
    assert weak["tdd"]["verdict"] == "fail" and weak["thd"]["verdict"] == "pass"
    for r in [*(weak[i] for i in harmonic), *strong.values()]:
        assert r["margin"] == pytest.approx(r["limit"] - r["value"])


def test_the_training_oscillation_is_at_the_methods_edge_on_a_weak_grid(case):
    # On a weak grid the 2 s step-synchronous oscillation is counted (it exceeds the
    # hysteresis band) at about one change a second, the analytic method's limit: an
    # interval with more than 600 changes needs a flicker-meter study, never a pass.
    result = _check(case, WEAK)
    outside = result["flicker"]["outside"]
    assert outside and all(u["counted_per_min"] > 60.0 for u in outside)
    assert "pq:flicker_meter" in {g["key"] for g in result["data_gaps"]}
    assert _rows(result)["pst"]["verdict"] == "unknown"
    assert result["verdict"] == "fail"  # TDD fails: a fail outranks incomplete


def test_overall_verdict_and_worst_limit(case):
    weak, strong = _check(case, WEAK), _check(case, STRONG)
    assert weak["verdict"] == "fail" and strong["verdict"] == "pass"
    rel = {
        r["id"]: r["margin"] / r["limit"]
        for r in weak["rows"]
        if r["verdict"] != "unknown"
    }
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
    result = _check(case, STRONG)
    u = result["flicker"]["worst"]
    assert u["changes"] > 0 and u["step_mw"] > 0
    screen = fl.flicker_table(
        pd.DataFrame(
            [
                {
                    "unit": "x",
                    "poc": "P",
                    "step_mva": u["step_mva"],
                    "changes_per_min": u["changes_per_min"],
                }
            ]
        ),
        {"P": STRONG["sk_mva"]},
        fl.Limits(pst=0.8),
    ).units.iloc[0]
    assert _rows(result)["pst"]["value"] == screen["pst"]  # the screen's own number
    d = 100.0 * u["step_mva"] / STRONG["sk_mva"]
    assert screen["pst"] == pytest.approx(fl.pst(d, u["changes_per_min"]), rel=1e-12)


def _by_hand(case, poc):
    """Pst per 10-min interval of each window, summed by hand (IEC 61000-3-3):
    one pass over the window, each change in the interval it ends in."""
    k = fi.voltage_form_mva(1.0, case["tan_phi"], poc["xr"])
    band = Q.HYSTERESIS_D_PCT / 100.0 * poc["sk_mva"] / k
    out = []
    for w in case["windows"]:
        n = int(len(w.facility_mw) * w.resolution_s // 600.0)
        d = [[] for _ in range(n)]
        for t, dp in fl.voltage_changes(w.facility_mw, w.resolution_s, band):
            d[min(int(t // 600.0), n - 1)].append(100.0 * k * abs(dp) / poc["sk_mva"])
        out.append([(sum(2.3 * x**3.2 for x in ds) / 600.0) ** (1 / 3.2) for ds in d])
    return out


def test_pst_is_the_worst_10_min_interval_by_hand(case):
    by_hand = _by_hand(case, STRONG)
    assert all(len(ps) == 6 for ps in by_hand)  # an hour is six intervals
    rows = _rows(_check(case, STRONG))
    assert rows["pst"]["value"] == pytest.approx(
        max(max(ps) for ps in by_hand), rel=1e-9
    )


def test_plt_is_the_cubic_mean_of_the_window_intervals(case):
    by_hand = _by_hand(case, STRONG)
    plt = max((sum(p**3 for p in ps) / len(ps)) ** (1 / 3) for ps in by_hand)
    rows = _rows(_check(case, STRONG))
    assert rows["plt"]["value"] == pytest.approx(plt, rel=1e-9)
    assert rows["plt"]["value"] <= rows["pst"]["value"]


# --- Acceptance: a limit tightened in the record flips the verdict ---------------------------


def test_a_tightened_thd_flips_the_verdict(case):
    thd = _rows(_check(case, STRONG))["thd"]["value"]
    tight = B.override(case["basis"], "thd", round(thd * 0.9, 6), "test: tighter")
    result = _check(case, STRONG, basis=tight)
    assert _rows(result)["thd"]["verdict"] == "fail"
    assert result["verdict"] == "fail"
    assert (
        result["criteria_judged"]["thd"]
        != _check(case, STRONG)["criteria_judged"]["thd"]
    )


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
    assert total == pytest.approx(
        40.0 * (spec.pue_at_design + spec.ups_distribution_loss_share)
    )


def test_unsupplied_inputs_are_listed_as_data_gaps(case):
    result = _check(case, STRONG)
    gaps = {g["key"]: g for g in result["data_gaps"]}
    assert set(gaps) == {
        "pq:spectrum:ups_rectifiers",
        "pq:spectrum:cooling_drives",
        "pq:power_factor:ups_rectifiers",
        "pq:power_factor:cooling_drives",
        "pq:power_factor:auxiliary",
        "pq:i_l",
        "pq:hysteresis",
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
    assert {r["verdict"] for r in result["rows"] if r["id"] not in ("pst", "plt")} == {
        "pass"
    }
    assert result["verdict"] == "incomplete"
    assert result["worst"]["id"] not in ("pst", "plt")


def test_changes_under_a_second_apart_need_a_flicker_meter_study(case):
    t = np.arange(0, 600.0, 0.1)
    fast = _window(
        30.0 + 15.0 * np.sign(np.sin(2 * np.pi * t / 1.0))
    )  # 2 changes a second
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
    result = _check(
        case, STRONG, windows=[_window(np.full(6000, 30.0)), _window(np.full(10, 30.0))]
    )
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
        _check(
            case,
            emissions=[{"unit": "a", "rated_mva": 1.0, "harmonic_source": "linear"}],
        )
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


# --- review: assumed X/R, window tails, fingerprint inputs ------------------------------------


def test_without_x_r_flicker_takes_the_x_r_free_bound(case):
    no_xr = {k: v for k, v in WEAK.items() if k != "xr"}
    bound, given = _check(case, no_xr), _check(case, WEAK)
    assert bound["poc"]["xr_assumed"] is True and given["poc"]["xr_assumed"] is False
    k_bound = np.hypot(1.0, case["tan_phi"])
    assert bound["flicker"]["worst"]["step_mva"] == pytest.approx(
        k_bound * bound["flicker"]["worst"]["step_mw"]
    )
    assert _rows(bound)["pst"]["value"] > _rows(given)["pst"]["value"]
    # Harmonics do not use X/R: the same numbers.
    assert _rows(bound)["thd"]["value"] == _rows(given)["thd"]["value"]


def test_a_dropped_tail_blocks_a_pass(case):
    result = _check(case, STRONG, windows=[_window(np.full(6500, 30.0))])
    gap = [g for g in result["data_gaps"] if g["key"].startswith("pq:window:")]
    assert gap and "50 s" in gap[0]["why"]
    assert _rows(result)["pst"]["value"] == 0.0
    assert _rows(result)["pst"]["verdict"] == "unknown"


def test_a_short_window_reason_states_its_length(case):
    result = _check(case, STRONG, windows=[_window(np.full(5999, 30.0))])
    assert any("599.9 s" in g["why"] for g in result["data_gaps"])


def test_one_interval_outside_the_method_blocks_a_pass_beside_a_judged_one(case):
    t = np.arange(0, 600.0, 0.1)
    fast = _window(30.0 + 15.0 * np.sign(np.sin(2 * np.pi * t / 1.0)))
    result = _check(case, STRONG, windows=[_window(np.full(6000, 30.0)), fast])
    assert _rows(result)["pst"]["value"] == 0.0
    assert _rows(result)["pst"]["verdict"] == "unknown"
    assert _rows(result)["plt"]["verdict"] == "unknown"
    assert len(result["flicker"]["outside"]) == 1


def test_a_step_above_the_methods_d_range_carries_the_screens_note(case):
    step = _window(np.r_[np.zeros(3000), np.full(3000, 4000.0)])
    result = _check(case, STRONG, windows=[step])
    u = result["flicker"]["outside"][0]
    assert u["pst"] is None and "flicker-meter study" in u["note"]
    assert _rows(result)["pst"]["verdict"] == "unknown"


def test_a_window_given_as_an_iterator_is_read_once(case):
    assert "pq:windows" in {
        g["key"] for g in _check(case, STRONG, windows=iter([]))["data_gaps"]
    }
    once = _check(case, STRONG, windows=iter(case["windows"]))
    assert _rows(once)["pst"]["value"] == _rows(_check(case, STRONG))["pst"]["value"]
    assert once["fingerprint"] == _check(case, STRONG)["fingerprint"]


def test_the_fingerprint_covers_tan_phi_law_windows_and_demo_spectra(case, monkeypatch):
    from gridspine.static import harmonics as hm

    base = _check(case, STRONG)["fingerprint"]
    other = Q.check(case["emissions"], case["windows"], case["basis"], STRONG, 0.2)
    assert other["fingerprint"] != base
    law = Q.check(
        case["emissions"],
        case["windows"],
        case["basis"],
        STRONG,
        case["tan_phi"],
        law="arithmetic",
    )
    assert law["fingerprint"] != base
    w = case["windows"][0]
    moved = SimpleNamespace(**{**vars(w), "facility_mw": w.facility_mw + 1e-6})
    assert (
        _check(case, STRONG, windows=[moved, *case["windows"][1:]])["fingerprint"]
        != base
    )
    spectra = {**hm.DEFAULT_SPECTRA, "6-pulse": {5: 31.0}}
    monkeypatch.setattr(hm, "DEFAULT_SPECTRA", spectra)
    assert _check(case, STRONG)["fingerprint"] != base


def test_the_fingerprint_covers_the_profiles_order_limits(case, monkeypatch):
    from gridspine.templates import grid_codes

    base = _check(case, STRONG)["fingerprint"]
    real = grid_codes.load_grid_code

    def orders_tighter(name):
        p = real(name)
        lim = p["harmonic_limits_pct"]
        return {
            **p,
            "harmonic_limits_pct": {**lim, "orders": {**lim["orders"], 5: 0.1}},
        }

    monkeypatch.setattr(grid_codes, "load_grid_code", orders_tighter)
    assert _check(case, STRONG)["fingerprint"] != base


def test_a_profile_without_order_or_plt_limits_has_no_such_row(case, monkeypatch):
    from gridspine.templates import grid_codes

    real = grid_codes.load_grid_code
    monkeypatch.setattr(
        grid_codes,
        "load_grid_code",
        lambda name: {
            k: v
            for k, v in real(name).items()
            if k not in ("harmonic_limits_pct", "plt_limit")
        },
    )
    result = _check(case, STRONG)
    assert set(_rows(result)) == {"thd", "tdd", "i_h", "pst"}
    assert result["verdict"] == "pass"


# --- review: sources, inputs and edge values -------------------------------------------------


def test_a_code_criterion_cites_its_clause_and_a_user_choice_its_note(case):
    basis = B.validate(case["basis"])
    basis["criteria"]["thd"] = {
        "value": 3.0,
        "unit": "%",
        "pass_rule": "<=",
        "source": "code",
        "cite": "SAGC (May 2026): harmonic voltage planning level",
    }
    rows = _rows(_check(case, STRONG, basis=basis))
    assert rows["thd"]["source"] == "SAGC (May 2026): harmonic voltage planning level"
    note = case["basis"]["criteria"]["pst"]["note"]
    assert rows["pst"]["source"] == f"user choice: {note}"


def test_a_zero_limit_exceeded_is_the_worst(case):
    zero = B.override(case["basis"], "thd", 0.0, "test: none allowed")
    result = _check(case, STRONG, basis=zero)
    assert result["worst"]["id"] == "thd" and result["verdict"] == "fail"


def test_a_row_without_a_limit_is_unknown():
    assert Q._row("x", "x", 1.0, None, "%", "s", False)["verdict"] == "unknown"
    assert Q._row("x", "x", None, 1.0, "%", "s", False)["verdict"] == "unknown"
    assert Q._row("x", "x", 1.0, 1.0, "%", "s", False)["verdict"] == "pass"


def test_none_reads_nan_as_missing_and_keeps_text():
    assert Q._none(float("nan")) is None and Q._none(None) is None
    assert Q._none(1.5) == 1.5 and Q._none("order 5") == "order 5"


@pytest.mark.parametrize("bad", [True, float("inf"), 0.0, -5.0, "x", None])
def test_a_short_circuit_level_that_is_not_positive_is_missing(case, bad):
    result = _check(case, {**STRONG, "sk_mva": bad})
    assert result["poc"]["sk_mva"] is None
    assert "pq:sk_mva" in {g["key"] for g in result["data_gaps"]}


def test_a_stated_demand_without_a_source_says_so(case):
    rows = _rows(_check(case, {**STRONG, "i_l_mva": 60.0}))
    assert "stated maximum demand" in rows["tdd"]["note"]


def test_no_rated_mva_anywhere_leaves_i_l_unknown(case):
    em = [dict(e, rated_mva=None) for e in case["emissions"]]
    result = _check(case, STRONG, emissions=em)
    assert result["poc"]["i_l_mva"] is None
    assert _rows(result)["tdd"]["verdict"] == "unknown"


@pytest.mark.parametrize(
    "share, units",
    [
        (0.0, {"ups_rectifiers", "cooling_drives"}),
        (1.0, {"ups_rectifiers", "auxiliary"}),
    ],
)
def test_a_zero_share_unit_is_left_out(case, share, units):
    assert {e["unit"] for e in Q.template_emission_set(case["spec"], share)} == units


@pytest.mark.parametrize("bad", [float("nan"), -0.1])
def test_a_bad_auxiliary_share_is_refused(case, bad):
    with pytest.raises(Q.PqCheckError, match="auxiliary share"):
        Q.template_emission_set(case["spec"], bad)


@pytest.mark.parametrize(
    "row, why",
    [
        ({"unit": 5, "source": "s"}, "unit name"),
        ({"unit": "  ", "source": "s"}, "unit name"),
        ({"unit": "a", "source": "  "}, "source"),
        ({"unit": "a", "source": 3}, "source"),
    ],
)
def test_an_emission_row_needs_a_name_and_a_source(case, row, why):
    with pytest.raises(Q.PqCheckError, match=why):
        _check(case, emissions=[{"rated_mva": 1.0, "harmonic_source": "linear", **row}])


@pytest.mark.parametrize("bad", [float("inf"), float("nan")])
def test_a_non_finite_tan_phi_is_refused(case, bad):
    with pytest.raises(Q.PqCheckError, match="tan phi"):
        Q.check(case["emissions"], [], case["basis"], STRONG, bad)


def test_a_zero_tan_phi_is_accepted(case):
    assert (
        Q.check(case["emissions"], [], case["basis"], STRONG, 0.0)["verdict"]
        == "incomplete"
    )


# --- GK A NOT OK @13ec4f8d: interval boundaries and the worst limit ---------------------------


def test_a_step_on_an_interval_boundary_is_counted(case):
    # One rise exactly at 600 s in a 20-min window: the second interval holds it.
    p = np.r_[np.full(6000, 30.0), np.full(6000, 60.0)]
    result = _check(case, STRONG, windows=[_window(p)])
    units = result["flicker"]["units"]
    assert [u["changes"] for u in units] == [0, 1]
    assert units[1]["step_mw"] == pytest.approx(30.0)
    assert _rows(result)["pst"]["value"] > 0


def test_a_ramp_across_an_interval_boundary_counts_whole(case):
    # A 60 s ramp of 30 MW from 570 s to 630 s is one 30 MW change, not two halves.
    p = np.r_[np.full(5700, 30.0), np.linspace(30.0, 60.0, 600), np.full(5700, 60.0)]
    result = _check(case, STRONG, windows=[_window(p)])
    steps = [u["step_mw"] for u in result["flicker"]["units"]]
    assert max(steps) == pytest.approx(30.0, rel=1e-3)
    assert sum(u["changes"] for u in result["flicker"]["units"]) == 1


def test_a_blocked_row_is_never_the_worst_limit(case):
    # A unit without input blocks every harmonic row (tdd and i_h have the smallest
    # margins); the worst limit is then a judged flicker row.
    em = [dict(e) for e in case["emissions"]] + [
        {"unit": "rack_dc", "rated_mva": 5.0, "harmonic_source": None, "source": "test"}
    ]
    result = _check(case, STRONG, emissions=em)
    rows = _rows(result)
    blocked = [
        r
        for r in rows.values()
        if r["verdict"] == "unknown" and r["margin"] is not None
    ]
    assert min(r["margin"] / r["limit"] for r in blocked) < min(
        rows[i]["margin"] / rows[i]["limit"] for i in ("pst", "plt")
    )
    assert result["worst"]["id"] in ("pst", "plt")


def test_a_build_without_gridspine_is_a_named_problem(case, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "gridspine.static", None)
    with pytest.raises(Q.PqCheckError, match="need the grid study engine"):
        _check(case, STRONG)


# --- GK A NOT OK @497bc3f6: the counted-rate guard ---------------------------------------------


def _toggles(n, low=30.0, swing=5.0, samples=6000, big=30.0):
    """A 600 s series at 0.1 s with exactly ``n`` voltage changes, evenly spaced;
    one high segment in the middle is ``big`` MW higher, so the steps are mixed and
    their equivalent rate stays far under the counted one."""
    p = np.full(samples, low)
    at = [round(i * samples / (n + 1)) for i in range(1, n + 1)]
    for i, (a, b) in enumerate(zip(at, [*at[1:], samples])):
        p[a:b] = low + swing * ((i + 1) % 2)
    mid = next(i for i in range(n // 2, n) if i % 2 == 0)
    p[at[mid] : at[mid + 1]] += big
    return p


def test_many_small_changes_beside_one_large_one_are_outside_the_method(case):
    # The equivalent rate of one large step and ~650 small ones is well under one a
    # minute, so the screen alone would judge it; the counted rate (65/min) is not.
    p = _toggles(650)
    result = _check(case, WEAK, windows=[_window(p)])
    u = result["flicker"]["units"][0]
    assert u["changes_per_min"] < 1.0 and u["counted_per_min"] > 60.0
    assert u["pst"] is None and u in result["flicker"]["outside"]
    assert "pq:flicker_meter" in {g["key"] for g in result["data_gaps"]}
    assert _rows(result)["pst"]["verdict"] == "unknown"
    assert result["verdict"] != "pass"


def test_changes_exactly_one_second_apart_are_judged_and_closer_are_not(case):
    at_edge = _check(case, WEAK, windows=[_window(_toggles(600))])
    u = at_edge["flicker"]["units"][0]
    assert u["changes"] == 600 and u["counted_per_min"] == 60.0
    assert u["pst"] is not None and not at_edge["flicker"]["outside"]
    closer = _check(case, WEAK, windows=[_window(_toggles(601))])
    u = closer["flicker"]["units"][0]
    assert u["changes_per_min"] < 60.0  # the screen's own range check passes it
    assert u["changes"] == 601 and u["pst"] is None
    assert closer["flicker"]["outside"] == [u]


def test_an_error_other_than_a_missing_gridspine_passes_through(case, monkeypatch):
    import builtins

    real = builtins.__import__

    def broken(name, *args, **kwargs):
        if name.startswith("gridspine"):
            raise RuntimeError("broken gridspine")
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", broken)
    with pytest.raises(RuntimeError, match="broken gridspine"):
        _check(case, STRONG)
