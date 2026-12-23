# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""AS-04: the GPU envelope's residual step and reactive swing feed the flicker screen."""
from __future__ import annotations

import json
import math

import pytest

from services import dc_load_profile as P
from services.adequacy import flicker_inputs as F
from services.adequacy import grid_readiness as G
from tests.test_grid_readiness import PROFILE, _project, _rows


def test_residuals_after_smoothing_with_a_reactive_swing():
    p_res, q_res = F.residual_swing(30.0, 10.0, 39.9, tan_phi_swing=0.1)
    assert p_res == pytest.approx(0.1)
    assert q_res == pytest.approx(0.1 * 40.0)  # 4.0 Mvar before any STATCOM


def test_residuals_never_go_negative_when_smoothing_exceeds_the_swing():
    assert F.residual_swing(30.0, 10.0, 80.0, tan_phi_swing=0.1) == pytest.approx((0.0, 4.0))
    assert F.residual_swing(30.0, 10.0, 80.0, tan_phi_swing=0.1, q_dyn_mvar=9.0) == pytest.approx((0.0, 0.0))


def test_voltage_form_on_a_250_mva_grid_with_xr_4():
    psi = math.atan(4.0)
    v = F.voltage_form_mva(0.1, 4.0, xr=4.0)
    assert v == pytest.approx(math.cos(psi) * 0.1 + math.sin(psi) * 4.0)
    assert v == pytest.approx(3.9049, abs=1e-3)
    assert v / 250.0 * 100.0 == pytest.approx(1.562, abs=1e-3)  # % of S_sc


def test_without_a_reactive_swing_the_result_is_the_p_only_form():
    p_res, q_res = F.residual_swing(30.0, 10.0, 39.9, tan_phi_swing=0.0)
    assert q_res == 0.0
    assert F.voltage_form_mva(p_res, q_res, xr=4.0) == pytest.approx(math.cos(math.atan(4.0)) * p_res)


def test_the_envelope_carries_an_assumed_reactive_swing(tmp_path):
    d, _ = _project(tmp_path, "eh_datacenter", dc_load={})
    env = json.loads((d / "eh_template.json").read_text())["dc_load"]["envelope"]
    assert env["phases"][0]["tan_phi_swing"] == pytest.approx(0.1)
    assert env["max"]["tan_phi_swing"] == pytest.approx(0.1)
    assert "tan_phi_swing" in P.SOURCES and P.SOURCES["tan_phi_swing"].startswith("assumed")


def test_flicker_row_reports_pst_from_the_envelope(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter", dc_load={})
    row = _rows(G.grid_readiness(d, n, PROFILE))["flicker"]
    assert row["project_value"] is not None and row["verdict"] in ("pass", "warn", "fail")
    assert "GPU envelope" in row["note"] and row["assumed"] is True
    assert row["flicker"]["envelope"]["unit"] == F.ENVELOPE_UNIT


def _mk(tmp_path, tan):
    p = tmp_path / str(tan)
    p.mkdir()
    return p


def test_a_larger_reactive_swing_raises_the_envelope_pst(tmp_path):
    def pst(tan):
        d, n = _project(_mk(tmp_path, tan), "eh_datacenter", dc_load={})
        meta = json.loads((d / "eh_template.json").read_text())
        meta["dc_load"]["envelope"]["max"]["tan_phi_swing"] = tan
        (d / "eh_template.json").write_text(json.dumps(meta))
        return _rows(G.grid_readiness(d, n, PROFILE))["flicker"]["flicker"]["pst"]

    assert pst(0.3) > pst(0.0)


def test_the_envelope_row_pins_step_rate_and_pst_by_hand(tmp_path):
    from gridspine.static import flicker as fl

    d, n = _project(tmp_path, "eh_datacenter", dc_load={})
    mx = json.loads((d / "eh_template.json").read_text())["dc_load"]["envelope"]["max"]
    row = _rows(G.grid_readiness(d, n, PROFILE))["flicker"]["flicker"]
    env = row["envelope"]
    swing = mx["swing_mw"] + mx["oscillation_amplitude_mw"]
    p_res = max(0.0, swing - env["p_sm_mw"])
    q_res = mx["tan_phi_swing"] * swing
    psi = math.atan(F.DEFAULT_XR)
    assert env["step_mva"] == pytest.approx(math.cos(psi) * p_res + math.sin(psi) * q_res)
    # r counts voltage changes: two per cycle, 120 / T, not 60 / T.
    assert env["changes_per_min"] == pytest.approx(120.0 / mx["oscillation_period_s"])
    d_pct = env["step_mva"] / row["sk_mva"] * 100.0
    # Pst of the lumped envelope alone, then the whole row (other units may add).
    assert fl.pst(d_pct, env["changes_per_min"]) > fl.pst(d_pct, 60.0 / mx["oscillation_period_s"])
    assert row["pst"] >= fl.pst(d_pct, env["changes_per_min"]) - 1e-9


# E6-08: the battery counts with the power and the energy it has left after its backup duty.
WEAK_GRID_MVA = 1000.0


def _storage_row(tmp_path, edit, envelope=None):
    d, n = _project(tmp_path, "eh_datacenter", dc_load={})
    n.buses.loc[n.buses["eh_poc"].astype(bool), "eh_sk_mva"] = WEAK_GRID_MVA
    edit(n)
    if envelope:
        meta = json.loads((d / "eh_template.json").read_text())
        envelope(meta)
        (d / "eh_template.json").write_text(json.dumps(meta))
    return _rows(G.grid_readiness(d, n, PROFILE))["flicker"]


def _hours(h):
    def edit(n):
        n.storage_units["max_hours"] = h
    return edit


def _no_storage(n):
    n.remove("StorageUnit", list(n.storage_units.index))


def test_a_battery_without_energy_leaves_the_flicker_row_as_without_a_battery(tmp_path):
    from gridspine.static import flicker as fl

    empty = _storage_row(_mk(tmp_path, "empty"), _hours(0.1))
    none = _storage_row(_mk(tmp_path, "none"), _no_storage)
    assert empty["project_value"] == none["project_value"] and empty["verdict"] == none["verdict"] == "warn"
    env = empty["flicker"]["envelope"]
    assert env["p_sm_mw"] == 0.0 and env["p_res_mw"] == pytest.approx(27.0)
    # By hand: (0.242536*27 + 0.970143*2.7) MVA on 1000 MVA, 60 changes a minute.
    step = (27.0 + 4.0 * 2.7) / math.sqrt(17.0)
    assert "off the swing" not in none["note"]
    assert "nothing off the swing: no energy is left after" in empty["note"]
    assert empty["project_value"] == pytest.approx(fl.pst(step / WEAK_GRID_MVA * 100.0, 60.0)) == pytest.approx(
        1.189, abs=1e-3)


def test_a_battery_with_energy_takes_the_swing_off_the_flicker_row(tmp_path):
    row = _storage_row(tmp_path, _hours(4.0))
    env = row["flicker"]["envelope"]
    assert row["verdict"] == "pass" and env["p_sm_mw"] + env["p_res_mw"] == pytest.approx(27.0)
    assert env["p_res_mw"] < 0.02 * 27.0


def test_a_battery_with_some_energy_takes_off_what_the_smoothing_screen_covers(tmp_path):
    from services.adequacy.smoothing import after_mitigation, smoothing_screen

    seen = {}

    def edit(n):
        n.storage_units.at["ups_battery", "p_nom"] = 10.0
        n.storage_units.at["ups_battery", "max_hours"] = 2.0
        seen["n"] = n

    row = _storage_row(tmp_path, edit)
    meta = json.loads(next(tmp_path.rglob("eh_template.json")).read_text())
    island = json.loads(next(tmp_path.rglob("island_config.json")).read_text())
    after = after_mitigation(smoothing_screen(seen["n"], island, meta["dc_load"]["envelope"], ramp_limit_mw_per_min=4.0,
                                              oscillation_limit_pct=1.0, connection_mw=40.0)["phases"][0])
    left = after["residual_step_mw"] + after["residual_amplitude_mw"]
    assert 0.0 < left < 27.0
    assert row["flicker"]["envelope"]["p_res_mw"] == pytest.approx(left)
    assert f"{27.0 - left:.3g} MW off the swing of 27 MW. " in row["note"]


def test_the_worst_phase_after_smoothing_decides(tmp_path):
    """A first phase with a small swing and a last one with the full swing: neither the order nor the first one
    alone decides."""
    def two(first, last):
        def change(meta):
            env = meta["dc_load"]["envelope"]
            (ph,) = env["phases"]
            env["phases"] = [{**ph, "swing_mw": s} for s in (first, last)]
        return change

    a = _storage_row(_mk(tmp_path, "a"), _hours(0.1), two(5.0, 23.4))["flicker"]["envelope"]
    b = _storage_row(_mk(tmp_path, "b"), _hours(0.1), two(23.4, 5.0))["flicker"]["envelope"]
    assert a["p_res_mw"] == b["p_res_mw"] == pytest.approx(27.0)


def test_a_ups_whose_walk_in_is_not_known_is_not_counted_and_said_so(tmp_path, monkeypatch):
    from services.adequacy import smoothing

    monkeypatch.setattr(smoothing, "_walk_in_s", lambda block: None)
    row = _storage_row(_mk(tmp_path, "weak"), _hours(4.0))
    assert row["verdict"] == "unknown" and row["project_value"] == pytest.approx(1.189, abs=1e-3)
    # The reason, what it does to the result and what to do, right after the figures.
    assert row["note"].split("). ", 1)[1].startswith(
        "“UPS battery” is not counted, because its walk-in time is not known. Without it the flicker is above the "
        "limit. With it, it may be lower. Set the walk-in time in the island settings, then check again. ")
    # Below the limit without the battery: it passes, whatever the battery adds.
    monkeypatch.setitem(globals(), "WEAK_GRID_MVA", 10000.0)
    row = _storage_row(_mk(tmp_path, "strong"), _hours(4.0))
    assert row["verdict"] == "pass"
    assert "walk-in time is not known. The flicker is below the limit without it. " in row["note"]


def test_a_ups_too_small_for_the_swing_whose_walk_in_is_not_known_is_not_a_plain_warning(tmp_path, monkeypatch):
    """The screen calls this phase short before it reads the walk-in; with the walk-in known the row passes."""
    from services.adequacy import smoothing

    def small(n):
        _hours(4.0)(n)
        n.storage_units.at["ups_battery", "p_nom"] = 26.0

    assert _storage_row(_mk(tmp_path, "known"), small)["verdict"] == "pass"
    monkeypatch.setattr(smoothing, "_walk_in_s", lambda block: None)
    row = _storage_row(_mk(tmp_path, "unknown"), small)
    # Not counted at all, as the larger one: the figure is the one without a battery.
    assert row["verdict"] == "unknown" and row["project_value"] == pytest.approx(1.189, abs=1e-3)
    assert "“UPS battery” is not counted, because its walk-in time is not known. " in row["note"]


def test_a_unit_without_its_inputs_beside_such_a_ups_never_reads_above_the_limit(tmp_path, monkeypatch):
    from services.adequacy import smoothing

    monkeypatch.setattr(smoothing, "_walk_in_s", lambda block: None)
    monkeypatch.setitem(globals(), "WEAK_GRID_MVA", 10000.0)

    def edit(n):
        _hours(4.0)(n)
        n.add("Link", "crusher", bus0="dc_mv", bus1="it_bus", p_nom=1.0)
        n.links["eh_process"] = [x == "crusher" for x in n.links.index]

    row = _storage_row(tmp_path, edit)
    assert row["verdict"] == "unknown" and row["project_value"] < row["limit"]
    assert row["flicker"]["no_input_units"] == ["crusher"]
    assert "Without it the flicker of the units that could be calculated is below the limit. " in row["note"]
    assert "above the limit." not in row["note"]


def test_without_a_figure_the_note_gives_the_cause_and_what_to_do():
    assert G._not_counted_words(["ups"], True, None, False) == (
        "“UPS” is not counted, because its walk-in time is not known. "
        "Set the walk-in time in the island settings, then check again")


def test_a_short_phase_leaves_out_only_the_ups_without_its_walk_in():
    lat = [{"unit": "bess", "kind": "bess"}, {"unit": "ups", "kind": "ups"}, {"unit": "gone", "kind": "ups"}]
    ph = {"units": ["bess", "ups"], "latency": lat, "missing": ["UPS walk-in not known"]}
    assert G._not_counted(ph, {}) == (["ups"], True)
    assert G._not_counted(ph, None) == (["bess", "ups"], True)
    assert G._not_counted({**ph, "missing": []}, {}) is None
    assert G._not_counted({"units": ["bess"]}, None) == (["bess"], False)
    assert G._not_counted({"units": []}, None) is None


def test_without_a_readable_ramp_limit_the_battery_is_not_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "_ramp_limit", lambda inp: (None, "not readable", False))
    row = _storage_row(tmp_path, _hours(4.0))
    assert row["verdict"] == "unknown"
    assert "because the ramp limit of the connection can't be read. Without " in row["note"]
    assert "Correct the ramp limit in the study basis, then check again. " in row["note"]


def test_without_an_island_sidecar_nothing_is_smoothed_in_any_phase(tmp_path):
    def change(meta):
        env = meta["dc_load"]["envelope"]
        env["phases"] = env["phases"] * 2
        env["max"].pop("tan_phi_swing")          # an envelope stored before the reactive swing: none is assumed

    def edit(n):
        next(tmp_path.rglob("island_config.json")).unlink()

    env = _storage_row(tmp_path, edit, change)["flicker"]["envelope"]
    assert (env["p_sm_mw"], env["p_res_mw"], env["q_res_mvar"]) == (0.0, pytest.approx(27.0), 0.0)


def test_a_process_unit_only_row_has_no_envelope_part(tmp_path):
    from tests.test_grid_readiness import _flicker_row_of, _flicker_site

    row = _flicker_row_of(tmp_path, _flicker_site())
    assert "envelope" not in row["flicker"] and row["project_value"] == pytest.approx(0.8963, abs=1e-4)


def test_the_smoothing_words_for_one_and_for_several_units():
    env = {"p_sm_mw": 0.0, "p_res_mw": 27.0}
    assert G._smoothing_words({"units": []}, env) is None
    assert G._smoothing_words({"units": ["bess_a"], "reserve_mwh": 2.0}, env) == (
        "“BESS a” takes nothing off the swing: too little power or energy is left after its backup duty")
    assert G._smoothing_words({"units": ["bess_a", "ups_b"], "reserve_mwh": 0.0}, env) == (
        "“BESS a” and “UPS b” take nothing off the swing: no energy is left after their backup duty")
    assert G._not_counted_words(["bess_a", "bess_b", "ups_c"], True, False, True) == (
        "“BESS a”, “BESS b” and “UPS c” are not counted, because the UPS walk-in time is not known; "
        "the flicker is below the limit without them")
