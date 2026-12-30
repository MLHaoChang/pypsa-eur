"""
DC grid readiness 02: the grid-readiness scorecard.

Generic (D2): every EH template gets a scorecard through what it writes into
the project, never by its id. A missing input reads ``unknown``, never
``pass``; a dynamic requirement is always ``unknown``; every limit cites its
source or says "assumed". The peak row and the create-time 422 of DC 01 are
one check (``site_peak.peak_check``).
"""
from __future__ import annotations

import json
import math
import pathlib
import sys

import numpy as np
import pandas as pd
import pypsa
import pytest

from models.flex_archetypes import DataCentreLoadSpec
from services.adequacy import grid_readiness as G
from services.adequacy import site_peak as SP
from services.dc_load_profile import DcLoadError

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402

TIDS = ("eh_datacenter", "eh_datacenter_staged", "eh_h2_hub", "eh_h2_hub_staged",
        "eh_microgrid", "eh_microgrid_staged")
DC_IDS = ("eh_datacenter", "eh_datacenter_staged")
ENVELOPE_ROWS = ("ramp_rate", "oscillation", "rapid_voltage_change")
PROFILE = "eu_rfg_dcc_ce"
FLOW_SECTIONS = {"project", "carriers", "connection", "loads", "assets", "profiles", "commercial",
                 "scenarios", "readiness", "results"}


def _project(tmp_path, tid, dc_load=None):
    """A project directory as the create-from-template route writes it, and its network."""
    d = tmp_path / tid
    d.mkdir()
    spec = T.dc_load_spec(tid, dc_load) if dc_load is not None else None
    n = T.BUILDERS[tid](load_spec=spec) if spec is not None else T.BUILDERS[tid]()
    T.write_sidecars(d, tid)
    if spec is not None:
        meta = json.loads((d / "eh_template.json").read_text())
        meta["dc_load"] = T.dc_load_meta(tid, spec)
        (d / "eh_template.json").write_text(json.dumps(meta))
    return d, n


def _rows(out) -> dict:
    return {r["id"]: r for r in out["rows"]}


# ── the template markings ───────────────────────────────────────────────────


@pytest.mark.parametrize("tid", TIDS)
def test_the_markings_match_the_built_network(tid):
    link, mw, eff, bus, sk, _lole = T._GRID_READINESS_SITE[tid]
    n = T.BUILDERS[tid]()
    assert SP.import_links(n) == [link]
    assert n.links.at[link, "p_nom"] == mw
    assert n.links.at[link, "efficiency"] == eff
    assert bool(n.buses.at[bus, "eh_poc"])
    if sk is None:
        assert not math.isfinite(float(n.buses.at[bus, "eh_sk_mva"]))
    else:
        assert n.buses.at[bus, "eh_sk_mva"] == sk


@pytest.mark.parametrize("tid", TIDS)
def test_each_marking_is_an_assumed_ledger_row_with_its_flow_target(tid):
    rows = {r["item"]: r for r in T.TEMPLATE_META[tid]["ledger"]}
    for item in ("connection_ramp", "oscillation", "import_efficiency"):
        assert item in rows, item
    for item in ("connection_ramp", "oscillation", "import_efficiency", "fault_level", "lole_goal"):
        r = rows.get(item)
        if r is None:
            continue
        assert r["source"] == "assumed" and r["note"].startswith("assumed")
        assert r["label"] and r["label"][0].isupper() and "_" not in r["label"]
        assert isinstance(r["value"], float) and r["unit"]
        assert r["section"] in FLOW_SECTIONS
        assert set(r) >= {"panel", "component", "entity", "field"}
    assert rows["connection_ramp"]["field"] == "connection_ramp"     # not Link.ramp_limit_up (p.u./h)
    if "lole_goal" in rows:
        assert (rows["lole_goal"]["section"], rows["lole_goal"]["panel"],
                rows["lole_goal"]["field"]) == ("scenarios", "simparams", "target_lole_h")


def test_the_ramp_marking_is_ten_percent_of_the_connection_per_minute():
    ramp = {r["item"]: r for r in T.TEMPLATE_META["eh_datacenter"]["ledger"]}["connection_ramp"]
    assert ramp["value"] == pytest.approx(4.0)


# ── every template produces a scorecard ─────────────────────────────────────


@pytest.mark.parametrize("tid", TIDS)
def test_every_template_produces_a_scorecard_whose_limits_cite_a_source(tmp_path, tid):
    d, n = _project(tmp_path, tid)
    out = G.grid_readiness(d, n, PROFILE)
    assert out["schema"] == G.SCHEMA and out["template_id"] == tid
    assert out["profile"] == {"id": PROFILE, "title": out["profile"]["title"], "error": None}
    for r in out["rows"]:
        assert r["verdict"] in G.VERDICTS
        assert isinstance(r["source"], str) and r["source"].strip(), r["id"]
        # a limit either reads "assumed" or cites a source that is not an assumption
        assert r["assumed"] or "assumed" not in r["source"], r["id"]
        assert r["section"] in FLOW_SECTIONS and r["target"]["section"] == r["section"]
        assert set(r["target"]) == {"section", "panel", "component", "entity", "field"}
    s = out["summary"]
    assert sum(s[v] for v in G.VERDICTS) == len(out["rows"])
    assert s["red_flags"] == s["fail"] + s["warn"]


@pytest.mark.parametrize("tid", TIDS)
def test_without_the_ai_profile_the_envelope_rows_are_unknown(tmp_path, tid):
    d, n = _project(tmp_path, tid)
    out = G.grid_readiness(d, n, PROFILE)
    rows = _rows(out)
    # Study harness 12: an off-grid template has no fault-level row to be unknown; it is excluded with the reason.
    gone = {e["id"]: e["reason"] for e in out["excluded"]}
    assert bool(gone) is tid.startswith("eh_microgrid")
    for rid in ENVELOPE_ROWS:
        if rid in gone:
            # SH 41: the connection's ramp and oscillation limits leave too, the tie being open.
            want = G.SK_OFF_GRID if rid == "rapid_voltage_change" else G.CONN_OFF_GRID
            assert gone[rid] == want and rid not in rows, rid
            continue
        assert rows[rid]["verdict"] == "unknown", rid
        if rid != "rapid_voltage_change" or rows[rid]["limit"] is not None:
            assert "load profile" in rows[rid]["note"] or "load-step profile" in rows[rid]["note"] \
                or "short-circuit level" in rows[rid]["note"]


@pytest.mark.parametrize("tid", DC_IDS)
def test_with_the_ai_profile_the_envelope_rows_are_red_flags_before_mitigation(tmp_path, tid):
    d, n = _project(tmp_path, tid, dc_load={})
    out = G.grid_readiness(d, n, PROFILE)
    rows = _rows(out)
    env = json.loads((d / "eh_template.json").read_text())["dc_load"]["envelope"]
    ramp = rows["ramp_rate"]
    assert ramp["project_value"] == pytest.approx(env["max"]["max_dp_dt_mw_per_s"] * 60.0, rel=1e-4)
    assert ramp["verdict"] == "fail" and "before mitigation" in ramp["note"]
    assert rows["oscillation"]["verdict"] == "fail"
    rvc = rows["rapid_voltage_change"]
    # AS-16: the voltage form (cos ψ·ΔP + sin ψ·ΔQ)/S_k at the assumed X/R 4 (cos ψ = 0.24254,
    # sin ψ = 0.97014) with ΔQ = tan φ_swing·ΔP; the X/R-free bound √(ΔP²+ΔQ²)/S_k decides when the
    # voltage form passes on the assumed X/R alone.
    swing, tan_phi = env["max"]["swing_mw"], env["max"]["tan_phi_swing"]
    form = swing * (0.24254 + 0.97014 * tan_phi) / 250.0 * 100.0
    bound = swing * math.sqrt(1.0 + tan_phi ** 2) / 250.0 * 100.0
    assert form > 3.0                                                # the voltage form decides on its own
    assert rvc["project_value"] == pytest.approx(form, rel=1e-4)
    assert rvc["voltage_form_pct"] == pytest.approx(form, rel=1e-4)
    assert rvc["xr_free_bound_pct"] == pytest.approx(bound, rel=1e-4)
    assert rvc["verdict"] == "warn" and rvc["assumed"] and "X/R 4" in rvc["note"]
    assert f"{swing:.4g} MW / 250 MVA" in rvc["note"]                # the P-only reference
    assert out["envelope"] is True


def test_the_dynamic_requirements_are_always_unknown(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter", dc_load={})
    out = G.grid_readiness(d, n, PROFILE)
    dyn = [r for r in out["rows"] if r["id"].startswith("dynamic:")]
    assert {r["id"] for r in dyn} == {"dynamic:frequency_ranges", "dynamic:rocof", "dynamic:frt",
                                       "dynamic:lfsm_o"}
    assert all(r["verdict"] == "unknown" and "EMT" in r["note"] for r in dyn)
    gen = G.grid_readiness(d, n, "generic_assumed")
    assert not [r for r in gen["rows"] if r["id"].startswith("dynamic:")]


def test_no_row_passes_on_a_missing_input(tmp_path):
    """No network, no sidecar, no envelope, no study: nothing may pass."""
    d = tmp_path / "bare"
    d.mkdir()
    out = G.grid_readiness(d, None, PROFILE)
    assert out["rows"] and all(r["verdict"] == "unknown" for r in out["rows"]
                               if not r["id"].startswith("dynamic:"))
    assert not [r for r in out["rows"] if r["verdict"] == "pass"]


def test_a_sidecar_removed_makes_its_rows_unknown(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    (d / "island_config.json").unlink()
    rows = _rows(G.grid_readiness(d, n, PROFILE))
    for rid in ("reactive_range", "frequency_support", "grid_former"):
        assert rows[rid]["verdict"] == "unknown" and "island requirements" in rows[rid]["note"], rid


def test_an_unknown_profile_is_reported_and_its_rows_unknown(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter", dc_load={})
    out = G.grid_readiness(d, n, "no_such_code")
    assert "unknown grid-code profile" in out["profile"]["error"]
    rows = _rows(out)
    assert rows["rapid_voltage_change"]["verdict"] == "unknown"
    assert rows["reactive_range"]["verdict"] == "unknown"


def test_a_stored_profile_with_an_angle_limit_of_90_degrees_or_more_is_a_profile_error(tmp_path):
    """A profile written before the 90 degree bound still loads as an error on the scorecard, not a crash."""
    from gridspine.templates.grid_codes import load_grid_code

    p = load_grid_code(PROFILE, raw=True)
    p["angle_limit_deg"] = {"value": 120.0, "clause": "Clause X.1", "source": "code"}
    codes = tmp_path / "codes"
    codes.mkdir()
    (codes / "wide_angle.yaml").write_text(json.dumps(p))
    d, n = _project(tmp_path, "eh_datacenter", dc_load={})
    out = G.grid_readiness(d, n, "wide_angle", profile_dirs=(codes,))
    assert "angle_limit_deg value must be an angle below 90 degrees" in out["profile"]["error"]
    rows = _rows(out)
    assert rows["rapid_voltage_change"]["verdict"] == "unknown"
    assert "angle_limit_deg" in rows["rapid_voltage_change"]["source"]


def test_a_user_built_project_gets_the_generic_placeholders_marked_assumed(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter", dc_load={})
    meta = json.loads((d / "eh_template.json").read_text())
    meta["ledger"] = []
    (d / "eh_template.json").write_text(json.dumps(meta))
    rows = _rows(G.grid_readiness(d, n, PROFILE))
    # DC40C-RAMP (a): no ledger row reads the study basis's ramp, the PQ profile's, not scaled to the 40 MW
    assert rows["ramp_rate"]["limit"] == 30.0
    assert rows["ramp_rate"]["source"] == ("PQ profile “Generic assumed limits (placeholder until a real grid code is "
                                          "supplied)”: not scaled to this connection")
    assert rows["ramp_rate"]["assumed"]
    assert rows["oscillation"]["limit"] == G.GENERIC_OSCILLATION_PCT
    assert rows["lole"]["verdict"] == "unknown" and rows["lole"]["limit"] is None


# ── units and edges ─────────────────────────────────────────────────────────


def test_one_mw_per_second_is_sixty_mw_per_minute():
    assert G.mw_per_s_to_mw_per_min(1.0) == 60.0


def _with_envelope(tmp_path, *, dp_dt=None, swing=None, amp=None, period=None):
    d, n = _project(tmp_path, "eh_datacenter", dc_load={})
    meta = json.loads((d / "eh_template.json").read_text())
    m = meta["dc_load"]["envelope"]["max"]
    for key, v in (("max_dp_dt_mw_per_s", dp_dt), ("swing_mw", swing),
                   ("oscillation_amplitude_mw", amp), ("oscillation_period_s", period)):
        if v is not None:
            m[key] = v
    (d / "eh_template.json").write_text(json.dumps(meta))
    return d, n


@pytest.mark.parametrize("dp_dt, verdict", [(4.0 / 60.0, "pass"), (4.0 / 60.0 * 1.001, "fail")])
def test_the_ramp_row_at_its_limit(tmp_path, dp_dt, verdict):
    d, n = _with_envelope(tmp_path, dp_dt=dp_dt)
    assert _rows(G.grid_readiness(d, n, PROFILE))["ramp_rate"]["verdict"] == verdict


# AS-16 (owner decision AS11B-RVC-1, GK A condition 1), at 250 MVA, the 3 % limit, X/R 4 assumed and
# the template's tan φ_swing 0.1: cos ψ = 1/√17 = 0.242536, sin ψ = 4/√17 = 0.970143.
#   voltage form d = S·(0.242536 + 0.1·0.970143)/250·100 = S·0.339550/2.5 → 3 % at S = 7.5/0.339550 = 22.0881 MW
#   X/R-free bound = S·√(1 + 0.1²)/250·100 = S·1.004988/2.5               → 3 % at S = 7.5/1.004988 = 7.46278 MW
# While X/R is assumed a pass needs both under the limit, so the verdict turns at 7.46278 MW.
@pytest.mark.parametrize("swing, verdict, value", [
    (7.5 / math.sqrt(1.01), "pass", 7.5 / math.sqrt(1.01) * 0.339550 / 2.5),   # bound exactly 3 %: d = 1.0136 %
    (7.47, "warn", 7.47 * 1.004988 / 2.5),                                    # bound 3.0029 % decides
    (22.088, "warn", 22.088 * 1.004988 / 2.5),                                # d = 2.99999 % passes alone: bound 8.8793 %
    (22.09, "warn", 22.09 * 0.339550 / 2.5),                                  # d = 3.0003 % over on its own
])
def test_the_voltage_change_row_at_the_profiles_limit(tmp_path, swing, verdict, value):
    d, n = _with_envelope(tmp_path, swing=swing)
    rvc = _rows(G.grid_readiness(d, n, PROFILE))["rapid_voltage_change"]
    assert rvc["verdict"] == verdict
    assert rvc["project_value"] == pytest.approx(value, abs=5e-5)              # stored to 4 decimals
    assert G._judge(rvc["project_value"], rvc["limit"], rvc["rule"]) == verdict  # the stored value re-judges


def test_a_voltage_change_that_passes_only_at_the_assumed_xr_warns(tmp_path):
    """20 MW: d = 20·0.339550/2.5 = 2.7164 % passes at X/R 4, but √(1.01)·20/2.5 = 8.0399 % does not:
    an assumed X/R never makes a pass (at X/R 1, d = 20·(0.7071 + 0.1·0.7071)/2.5 = 6.2225 %)."""
    d, n = _with_envelope(tmp_path, swing=20.0)
    rvc = _rows(G.grid_readiness(d, n, PROFILE))["rapid_voltage_change"]
    assert rvc["verdict"] == "warn" and rvc["project_value"] == pytest.approx(8.0399, rel=1e-4)
    assert rvc["voltage_form_pct"] == pytest.approx(2.7164, rel=1e-4)
    assert "the voltage form at the assumed x/r 4 passes" in rvc["note"].lower()


def test_a_small_voltage_change_passes_on_both_forms(tmp_path):
    """5 MW: d = 5·0.339550/2.5 = 0.6791 % and the bound 5·1.004988/2.5 = 2.0100 %: both pass; the
    row shows the voltage form."""
    d, n = _with_envelope(tmp_path, swing=5.0)
    rvc = _rows(G.grid_readiness(d, n, PROFILE))["rapid_voltage_change"]
    assert rvc["verdict"] == "pass" and rvc["project_value"] == pytest.approx(0.6791, rel=1e-4)
    assert rvc["assumed"] and "X/R-free bound √(ΔP² + ΔQ²)/S_k is 2.01 %" in rvc["note"]
    assert "does not" not in rvc["note"]


def test_the_voltage_change_reads_the_envelopes_tan_phi(tmp_path):
    """tan φ 0.5 at 4 MW: d = 4·(0.242536 + 0.5·0.970143)/2.5 = 1.1642 %; bound 4·√1.25/2.5 = 1.7889 %."""
    d, n = _with_envelope(tmp_path, swing=4.0)
    meta = json.loads((d / "eh_template.json").read_text())
    meta["dc_load"]["envelope"]["max"]["tan_phi_swing"] = 0.5
    (d / "eh_template.json").write_text(json.dumps(meta))
    rvc = _rows(G.grid_readiness(d, n, PROFILE))["rapid_voltage_change"]
    assert rvc["verdict"] == "pass" and rvc["project_value"] == pytest.approx(1.1642, rel=1e-4)
    assert "tan φ_swing 0.5" in rvc["note"]


def test_a_capacitive_or_missing_tan_phi_never_lowers_the_voltage_change(tmp_path):
    """A negative tan φ floors ΔQ at 0 (d = 5·0.242536/2.5 = 0.4851 %); a missing one takes the
    assumed 0.1 (0.6791 %) and says so."""
    d, n = _with_envelope(tmp_path, swing=5.0)
    meta = json.loads((d / "eh_template.json").read_text())
    meta["dc_load"]["envelope"]["max"]["tan_phi_swing"] = -0.3
    (d / "eh_template.json").write_text(json.dumps(meta))
    assert _rows(G.grid_readiness(d, n, PROFILE))["rapid_voltage_change"]["project_value"] == \
        pytest.approx(0.4851, rel=1e-3)
    del meta["dc_load"]["envelope"]["max"]["tan_phi_swing"]
    (d / "eh_template.json").write_text(json.dumps(meta))
    rvc = _rows(G.grid_readiness(d, n, PROFILE))["rapid_voltage_change"]
    assert rvc["project_value"] == pytest.approx(0.6791, rel=1e-4) and "assumed tan φ_swing 0.1" in rvc["note"]


@pytest.mark.parametrize("amp, period, verdict", [
    (0.2, 10.0, "pass"),            # 0.4 MW p-p = 1 % of 40 MW, at 0.1 Hz
    (0.21, 10.0, "fail"),
    (5.0, 20.0, "pass"),            # 0.05 Hz: outside the band of concern
])
def test_the_oscillation_row(tmp_path, amp, period, verdict):
    d, n = _with_envelope(tmp_path, amp=amp, period=period)
    assert _rows(G.grid_readiness(d, n, PROFILE))["oscillation"]["verdict"] == verdict


@pytest.mark.parametrize("sk, verdict", [(150.0, "pass"), (145.0, "warn")])
def test_the_scr_row_at_three(tmp_path, sk, verdict):
    d, n = _project(tmp_path, "eh_datacenter")
    n.buses.at["grid", "eh_ibr_mva"] = 50.0                      # stated, above the 44 MVA of converters
    n.buses.at["grid", "eh_sk_mva"] = sk                         # SCR 3.0 / 2.9
    row = _rows(G.grid_readiness(d, n, PROFILE))["scr"]
    assert row["verdict"] == verdict and row["assumed"]


def test_scr_without_a_fault_level_is_unknown(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    n.buses.at["grid", "eh_sk_mva"] = float("nan")
    assert _rows(G.grid_readiness(d, n, PROFILE))["scr"]["verdict"] == "unknown"


# ── the peak check: one function for the 422 and the row ───────────────────


@pytest.mark.parametrize("tid", TIDS)
def test_the_peak_row_reads_the_same_check_as_the_create_time_refusal(tmp_path, tid):
    d, n = _project(tmp_path, tid)
    out = G.grid_readiness(d, n, PROFILE)
    rows = [r for r in out["rows"] if r["id"].startswith("energization_peak")]
    if tid.startswith("eh_microgrid"):
        # SH 41: the off-grid templates' tie is open, so the peak row is excluded, not judged.
        gone = {e["id"]: e["reason"] for e in out["excluded"] if e["id"].startswith("energization_peak")}
        assert not rows and gone and set(gone.values()) == {G.CONN_OFF_GRID}
        return
    checked = SP.peak_check(n, T.ISLAND_CONFIG.get(tid))
    if all(c["energized_mw"] <= 0 for c in checked):
        assert [r["verdict"] for r in rows] == ["unknown"] and "normally open" in rows[0]["note"]
        return
    assert [r["id"] for r in rows] == [f"energization_peak:{c['period']}" for c in checked]
    for r, c in zip(rows, checked):
        assert r["limit"] == pytest.approx(c["cap_mw"], abs=1e-3)
        assert r["project_value"] == pytest.approx(c["load_mw"], abs=1e-3)
        assert (r["verdict"] == "fail") == (c["headroom_mw"] < -1e-9)


def _one_period(import_mw=40.0, gen_pu=None, schedule=None, load=None):
    """A bare 48-hour site: one import Link, one load, no gensets."""
    snaps = pd.date_range("2030-01-01", periods=48, freq="h")
    n = pypsa.Network()
    n.set_snapshots(snaps)
    n.add("Bus", "grid")
    n.add("Bus", "site")
    n.buses["eh_poc"] = [True, False]
    n.add("Link", "grid_import", bus0="grid", bus1="site", p_nom=import_mw, efficiency=1.0)
    n.links["eh_role"] = "grid_import"
    n.add("Load", "demand", bus="site")
    n.loads_t.p_set = pd.DataFrame({"demand": load}, index=snaps)
    if gen_pu is not None:
        n.links_t.p_max_pu = pd.DataFrame({"grid_import": gen_pu}, index=snaps)
    if schedule is not None:
        n.links_t["eh_energization_mw"] = pd.DataFrame({"grid_import": schedule}, index=snaps)
    return n


def test_an_energization_step_inside_the_period_is_checked_hour_by_hour():
    """10 MW for the first day, 40 MW after; the 30 MW peak falls after the
    step. The period minimum (10 MW) would refuse it; hour by hour it fits."""
    load = np.r_[np.full(24, 8.0), np.full(24, 30.0)]
    n = _one_period(schedule=np.r_[np.full(24, 10.0), np.full(24, 40.0)], load=load)
    (row,) = SP.peak_check(n, None)
    assert row["headroom_mw"] == pytest.approx(2.0)                  # hour 0-23: 10 - 8
    assert row["load_mw"] == 8.0 and row["cap_mw"] == 10.0
    assert row["peak_mw"] == 30.0 and row["energized_max_mw"] == 40.0


def test_a_p_max_pu_dip_at_the_peak_hour_fails():
    """The Link is derated to half at the peak hour: the period's highest
    p_max_pu would pass it; hour by hour it does not fit."""
    load = np.full(48, 15.0)
    load[30] = 30.0
    pu = np.ones(48)
    pu[30] = 0.5
    n = _one_period(gen_pu=pu, load=load)
    (row,) = SP.peak_check(n, None)
    assert row["headroom_mw"] == pytest.approx(-10.0)
    assert row["binding_snapshot"].startswith("2030-01-02 06:00")
    assert row["load_mw"] == 30.0 and row["cap_mw"] == 20.0


def test_the_microgrids_open_tie_supplies_nothing():
    n = T.BUILDERS["eh_microgrid"]()
    assert all(r["energized_mw"] == 0.0 for r in SP.peak_check(n, T.ISLAND_CONFIG["eh_microgrid"]))


def test_the_peak_cap_takes_the_poc_links_losses():
    n = T.BUILDERS["eh_datacenter"]()
    (row,) = SP.peak_check(n, T.ISLAND_CONFIG["eh_datacenter"])
    assert row["delivered_mw"] == pytest.approx(40.0 * 0.995)
    assert row["cap_mw"] == pytest.approx(40.0 * 0.995 + 30.0)       # 4 × 10 MW gensets, N+1


# ── ride-through batteries in the peak check (DC 03) ────────────────────────


def _rt_site(load, import_mw=40.0, p_nom=20.0, max_hours=1.0, extendable=False, sustained_h=1.0,
             rts=("rt",), critical=None, eta=1.0):
    """A bare site with one ride-through battery; ``critical`` is the critical
    load's MW (a second Load), absent by default."""
    n = _one_period(import_mw=import_mw, load=np.asarray(load, dtype=float))
    n.add("StorageUnit", "rt", bus="site", p_nom=p_nom, max_hours=max_hours,
          efficiency_dispatch=eta, efficiency_store=eta, p_nom_extendable=extendable)
    units = {"rt": {"kind": "bess"}}
    if critical is not None:
        n.add("Load", "critical", bus="site", p_set=critical)
        units["critical"] = {"kind": "load", "critical": True}
    island = {"units": units,
              "requirements": {"sustained_h": {"value": sustained_h, "source": "assumed"}}}
    if rts is not None:
        island["requirements"]["ride_through_storage"] = list(rts)
    return n, island


def test_a_battery_does_not_cover_a_deficit_longer_than_its_energy():
    """20 MW / 20 MWh against a 15 MW shortfall for 3 h: it runs out after
    1.33 h, so the third hour falls short by the full 15 MW."""
    load = np.full(48, 30.0)
    load[10:13] = 55.0
    n, island = _rt_site(load)
    (row,) = SP.peak_check(n, island)
    assert row["headroom_mw"] == pytest.approx(-15.0)                # 15 + 5 MWh, then empty
    assert row["binding_snapshot"].startswith("2030-01-01 12:00")
    assert row["firm"][1]["mw"] == 0.0
    assert "20 MWh above the" in row["firm"][1]["rule"]


def test_the_outage_reserve_is_not_spent_on_the_peak():
    """A 20 MW critical load, no gensets, 1 h ride-through: R = 20 MWh = E,
    so nothing is free and the 15 MW shortfall stands."""
    load = np.full(48, 30.0)
    load[10] = 55.0
    n, island = _rt_site(load - 20.0, critical=20.0)
    (row,) = SP.peak_check(n, island)
    assert row["firm"][1]["mw"] == 0.0
    assert row["headroom_mw"] == pytest.approx(-15.0)
    assert "0 MWh above the 20 MWh outage reserve" in row["firm"][1]["rule"]


def test_the_battery_recharges_between_runs():
    """Two 1 h, 15 MW shortfalls a day apart, 20 MWh: the headroom between
    refills it (η = 0.9 both ways), so both are covered."""
    load = np.full(48, 30.0)
    load[[5, 29]] = 55.0
    n, island = _rt_site(load, eta=0.9)
    (row,) = SP.peak_check(n, island)
    assert row["headroom_mw"] == pytest.approx(0.0, abs=1e-9)
    assert row["firm"][1]["mw"] == pytest.approx(15.0)


def test_without_ride_through_storage_named_every_bess_is_ride_through():
    load = np.full(48, 30.0)
    load[10] = 50.0
    n, island = _rt_site(load, rts=None)
    assert SP.peak_check(n, island)[0]["headroom_mw"] == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("change, why", [
    ({"extendable": True}, "no committed ride-through battery"),
    ({"rts": ()}, "no committed ride-through battery"),
    ({"sustained_h": 0}, "no sustained ride-through time"),
])
def test_no_battery_shaves_without_a_committed_unit_or_a_ride_through_time(change, why):
    load = np.full(48, 30.0)
    load[10] = 50.0
    n, island = _rt_site(load, **change)
    (row,) = SP.peak_check(n, island)
    assert row["firm"][1]["mw"] == 0.0 and why in row["firm"][1]["rule"]
    assert row["headroom_mw"] == pytest.approx(-10.0)
    assert "batteries" not in SP.describe(row)
    (row,) = SP.peak_check(n, None)
    assert row["firm"][1]["rule"] == "no island sidecar: no battery is counted as firm"


def test_a_battery_built_after_the_period_shaves_nothing_in_it():
    load = np.full(48, 30.0)
    load[10] = 50.0
    n, island = _rt_site(load)
    n.storage_units.at["rt", "build_year"] = 2035
    (row,) = SP.peak_check(n, island)                               # the 2030 period
    assert row["firm"][1]["mw"] == 0.0 and row["headroom_mw"] == pytest.approx(-10.0)


def test_a_retired_battery_shaves_only_the_periods_it_is_still_in_service():
    """Built in 2030 with a 5-year life: in service from 2030 through 2034, and
    out in 2035, the year it reaches build + life. The peak check asks each
    period on its own, so a 10 MW shortfall (50 MW load on a 40 MW import) is
    shaved in 2030 and stands in 2035. Without a build
    year the same life counts from the plan's first period, as in the solve,
    and the battery is there before the plan too."""
    periods = [2030, 2035]
    steps = pd.date_range("2030-01-01", periods=4, freq="h")
    idx = pd.MultiIndex.from_product([periods, steps], names=["period", "timestep"])
    n = pypsa.Network()
    n.set_snapshots(idx)
    n.add("Bus", "grid")
    n.add("Bus", "site")
    n.buses["eh_poc"] = [True, False]
    n.add("Link", "grid_import", bus0="grid", bus1="site", p_nom=40.0, efficiency=1.0)
    n.links["eh_role"] = "grid_import"
    n.add("Load", "demand", bus="site")
    n.loads_t.p_set = pd.DataFrame(
        {"demand": np.tile(np.array([30.0, 50.0, 30.0, 30.0]), len(periods))}, index=idx)
    n.add("StorageUnit", "rt", bus="site", p_nom=20.0, max_hours=1.0,
          efficiency_dispatch=1.0, efficiency_store=1.0, build_year=2030, lifetime=5)
    island = {"units": {"rt": {"kind": "bess"}},
              "requirements": {"sustained_h": {"value": 1.0, "source": "assumed"},
                               "ride_through_storage": ["rt"]}}

    for year, names in ((2029, []), (2030, ["rt"]), (2034, ["rt"]), (2035, [])):
        rt = SP.ride_through_batteries(n, island, year)
        assert rt["names"] == names
        if names:
            assert rt["p_mw"] == 20.0 and rt["e_mwh"] == 20.0 and rt["reason"] is None
        else:
            assert rt["reason"] == "no committed ride-through battery"

    rows = {r["period"]: r for r in SP.peak_check(n, island)}
    assert rows["2030"]["firm"][1]["mw"] == pytest.approx(10.0)
    assert rows["2030"]["headroom_mw"] == pytest.approx(0.0)
    assert rows["2035"]["firm"][1]["mw"] == 0.0
    assert rows["2035"]["headroom_mw"] == pytest.approx(-10.0)
    assert rows["2035"]["firm"][1]["rule"] == "no committed ride-through battery"

    n.storage_units.at["rt", "build_year"] = 0
    for year, names in ((2029, ["rt"]), (2030, ["rt"]), (2034, ["rt"]), (2035, []), (2099, [])):
        assert SP.ride_through_batteries(n, island, year)["names"] == names


@pytest.mark.parametrize("tid, product", [("eh_h2_hub", "h2_offtake"), ("eh_h2_hub_staged", "h2_offtake"),
                                          ("eh_ammonia_staged", "nh3_delivery")])
def test_a_product_offtake_is_not_electric_peak_load(tid, product):
    """The H2 and NH3 offtakes sit on product buses: the electric peak check
    counts the AC process load only."""
    n = T.BUILDERS[tid]()
    assert product in n.loads.index and SP.electric_loads(n) == ["process_load"]
    for row in SP.peak_check(n, T.ISLAND_CONFIG.get(tid)):
        mask = [str(s).startswith(row["period"]) or row["period"] in str(s) for s in n.snapshots]
        assert row["peak_mw"] == pytest.approx(float(n.loads_t.p_set["process_load"][mask].max()))


def test_a_load_on_an_unknown_electric_carrier_counts_and_an_offtake_does_not():
    """A Load on a "low voltage" bus is electric (an unknown carrier counts);
    one on an H2 bus is an offtake, left out and named in the row."""
    n = _one_period(load=np.full(48, 10.0))
    n.add("Bus", "lv", carrier="low voltage")
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "homes", bus="lv", p_set=5.0)
    n.add("Load", "h2_offtake", bus="h2", p_set=25.0)
    assert SP.electric_loads(n) == ["demand", "homes"]
    (row,) = SP.peak_check(n, None)
    assert row["peak_mw"] == pytest.approx(15.0)
    assert row["not_electric"] == ["h2_offtake on h2 (H2)"]


def test_the_h2_hubs_site_battery_and_the_data_centres_cap():
    """The H2 hub's 20 MW / 40 MWh site battery delivers 0.95 × 40 = 38 MWh;
    its critical process load, with no genset, needs its peak for the 1 h
    ride-through (43.65 MWh), so nothing is free and the cap is the import.
    The data-centre campus names only its extendable bess_new, so its cap
    stays the import plus the gensets."""
    n = T.BUILDERS["eh_h2_hub"]()
    (row,) = SP.peak_check(n, T.ISLAND_CONFIG["eh_h2_hub"])
    reserve = float(n.loads_t.p_set["process_load"].max()) * 1.0
    assert reserve > 38.0
    assert row["firm"][1]["mw"] == 0.0
    assert row["cap_mw"] == pytest.approx(row["delivered_mw"])
    assert f"20 MW / 38 MWh, 0 MWh above the {reserve:.4g} MWh outage reserve" in row["firm"][1]["rule"]
    n = T.BUILDERS["eh_datacenter"]()
    (row,) = SP.peak_check(n, T.ISLAND_CONFIG["eh_datacenter"])
    assert row["firm"][1]["mw"] == 0.0
    assert row["cap_mw"] == pytest.approx(40.0 * 0.995 + 30.0)


def _at_cap_spec(tid, it_mw):
    return {"phases": [{"cod": "2030-01-01", "it_mw": it_mw}]}


def test_at_the_cap_the_refusal_and_the_row_agree(tmp_path):
    """Size the single-year campus's IT load so its peak sits just under and
    just over the cap: the 422 and the scorecard flip together."""
    tid = "eh_datacenter"

    def spec(it):
        return DataCentreLoadSpec.model_validate({**T.dc_load_preset(tid), **_at_cap_spec(tid, it),
                                                  "ai_workload": {}})

    def peak(it):
        (row,) = SP.peak_check(T.BUILDERS[tid](load_spec=spec(it)), T.ISLAND_CONFIG[tid])
        return row

    lo, hi = peak(36.0), peak(60.0)                    # the peak is affine in IT MW
    slope = (hi["load_mw"] - lo["load_mw"]) / 24.0
    at_cap = 36.0 + (lo["cap_mw"] - lo["load_mw"]) / slope
    for it, refused in ((at_cap - 0.01, False), (at_cap + 0.01, True)):
        raw = _at_cap_spec(tid, it)
        if refused:
            with pytest.raises(DcLoadError, match=r"above the 40 MW energized import \(× 0.995 efficiency\)"):
                T.dc_load_spec(tid, raw)
        else:
            T.dc_load_spec(tid, raw)
        d = tmp_path / f"cap_{refused}"
        d.mkdir()
        T.write_sidecars(d, tid)
        out = G.grid_readiness(d, T.BUILDERS[tid](load_spec=spec(it)), PROFILE)
        (row,) = [r for r in out["rows"] if r["id"].startswith("energization_peak")]
        assert (row["verdict"] == "fail") is refused


@pytest.mark.parametrize("tid, raw, refused_period", [
    ("eh_datacenter_staged", {"phases": [{"cod": f"{y}-01-01", "it_mw": 60.0} for y in (2027, 2030, 2035)]},
     "2027"),
    ("eh_datacenter_staged", {}, None),
    ("eh_datacenter", {"phases": [{"cod": "2030-01-01", "it_mw": 80.0}]}, "2030"),
    ("eh_datacenter", {}, None),
])
def test_the_refusal_and_the_row_agree_on_both_data_center_templates(tmp_path, tid, raw, refused_period):
    if refused_period:
        with pytest.raises(DcLoadError, match=f"the {refused_period} peak is"):
            T.dc_load_spec(tid, raw)
    else:
        T.dc_load_spec(tid, raw)
    spec = DataCentreLoadSpec.model_validate({**T.dc_load_preset(tid), **raw, "ai_workload": {}})
    d = tmp_path / "p"
    d.mkdir()
    T.write_sidecars(d, tid)
    rows = [r for r in G.grid_readiness(d, T.BUILDERS[tid](load_spec=spec), PROFILE)["rows"]
            if r["id"].startswith("energization_peak")]
    failed = [r["id"].split(":")[1] for r in rows if r["verdict"] == "fail"]
    assert (failed[:1] or [None])[0] == refused_period


def test_headroom_below_the_in_hour_step_is_a_warning(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter", dc_load={})
    (row,) = SP.peak_check(n, T.ISLAND_CONFIG["eh_datacenter"])
    uplift = _uplift(d, n, row["period"])
    assert uplift and uplift > 0
    n.links.at["grid_import", "p_nom"] -= (row["headroom_mw"] - uplift / 2) / 0.995
    (peak,) = [r for r in G.grid_readiness(d, n, PROFILE)["rows"] if r["id"].startswith("energization_peak")]
    assert peak["verdict"] == "warn" and "in-hour" in peak["note"]


def _uplift(d, n, period):
    step = G._in_hour_step(G._Inputs(d, n, None, None, None, None), period)
    return None if step is None else step[0]


def _peak_at_headroom(d, n, headroom_mw):
    """The energization-peak row with the import cut to ``headroom_mw`` above the binding hour."""
    (row,) = SP.peak_check(n, T.ISLAND_CONFIG["eh_datacenter"])
    n.links.at["grid_import", "p_nom"] -= (row["headroom_mw"] - headroom_mw) / row["efficiency"]
    (peak,) = [r for r in G.grid_readiness(d, n, PROFILE)["rows"] if r["id"].startswith("energization_peak")]
    return peak


# DC 05c: the default spec's training step at the 2030 phase is 1.014 MW
# (IT MW × (full − training hourly mean) × PUE); the boundaries pin literals.
TRAINING_STEP_MW = 1.014


@pytest.mark.parametrize("kind, verdict, words", [
    ("ai_training", "warn", "the in-hour step of the AI-training load is about 1.01 MW above the hourly mean"),
    ("inference", "pass", "the inference load: no in-hour step is modelled above the hourly mean"),
    ("flat", "pass", "the load: no in-hour step is modelled above the hourly mean"),
])
def test_the_in_hour_step_follows_the_workload_kind(tmp_path, kind, verdict, words):
    """Headroom of 0.5 MW, inside the training step: only a training load warns."""
    d, n = _project(tmp_path, "eh_datacenter", dc_load={"utilisation": kind})
    (row,) = SP.peak_check(n, T.ISLAND_CONFIG["eh_datacenter"])
    assert _uplift(d, n, row["period"]) == pytest.approx(TRAINING_STEP_MW if kind == "ai_training" else 0.0)
    peak = _peak_at_headroom(d, n, 0.5)
    assert peak["verdict"] == verdict and words.lower() in peak["note"].lower()
    assert "AI-training step" not in peak["note"]


@pytest.mark.parametrize("headroom, verdict", [(0.29, "warn"), (0.32, "pass")])
def test_a_mixed_load_steps_by_its_training_share(tmp_path, headroom, verdict):
    """0.3 × 1.014 = 0.3042 MW: just below warns, just above passes."""
    d, n = _project(tmp_path, "eh_datacenter",
                    dc_load={"utilisation": "mixed", "workload_mix": {"training_share": 0.3}})
    (row,) = SP.peak_check(n, T.ISLAND_CONFIG["eh_datacenter"])
    assert _uplift(d, n, row["period"]) == pytest.approx(0.3042)
    peak = _peak_at_headroom(d, n, headroom)
    assert peak["verdict"] == verdict
    assert "the in-hour step of the mixed load (its 0.3 training share) is about 0.304 mw" in peak["note"].lower()


def test_a_mixed_load_without_its_mix_takes_the_default_half(tmp_path):
    """The default WorkloadMixSpec, as the hourly shape reads it: 0.5 × 1.014 MW."""
    d, n = _project(tmp_path, "eh_datacenter", dc_load={"utilisation": "mixed"})
    raw = json.loads((d / "eh_template.json").read_text())
    raw["dc_load"]["spec"].pop("workload_mix", None)
    (d / "eh_template.json").write_text(json.dumps(raw))
    assert _uplift(d, n, "2030") == pytest.approx(0.507)


def test_an_unreadable_spec_claims_no_step(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter", dc_load={"utilisation": "ai_training"})
    raw = json.loads((d / "eh_template.json").read_text())
    raw["dc_load"]["spec"]["utilisation"] = "not-a-kind"
    (d / "eh_template.json").write_text(json.dumps(raw))
    assert _uplift(d, n, "2030") is None
    peak = _peak_at_headroom(d, n, 0.5)
    assert peak["verdict"] == "pass" and "in-hour" not in peak["note"]


def test_a_kind_not_listed_keeps_the_training_step(tmp_path, monkeypatch):
    """A kind added later is never read as stepless: it keeps the full training step."""
    from models.flex_archetypes import DataCentreLoadSpec as Spec

    d, n = _project(tmp_path, "eh_datacenter", dc_load={"utilisation": "ai_training"})
    real = Spec.model_validate.__func__
    monkeypatch.setattr(Spec, "model_validate", classmethod(
        lambda cls, raw, *a, **k: real(cls, raw, *a, **k).model_copy(update={"utilisation": "batch"})))
    (row,) = SP.peak_check(n, T.ISLAND_CONFIG["eh_datacenter"])
    assert _uplift(d, n, row["period"]) == pytest.approx(TRAINING_STEP_MW)


# ── reactive range, support, grid former, ride-through ──────────────────────


def _edit_island(d, fn):
    raw = json.loads((d / "island_config.json").read_text())
    fn(raw)
    (d / "island_config.json").write_text(json.dumps(raw))


def test_the_reactive_range_counts_gfm_and_gfl_qu_units_at_rated_p(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    row = _rows(G.grid_readiness(d, n, PROFILE))["reactive_range"]
    # bess_new (gfm_droop) is extendable and unsized: only the 4 MW PV counts so far
    assert row["project_value"] == pytest.approx(4.0 * math.tan(math.acos(0.95)), rel=1e-4)
    assert row["limit"] == pytest.approx(0.48 * 40.0)
    assert row["verdict"] == "unknown" and "\u201cBESS new\u201d" in row["note"]
    n.storage_units.at["bess_new", "p_nom_extendable"] = False
    n.storage_units.at["bess_new", "p_nom"] = 60.0
    row = _rows(G.grid_readiness(d, n, PROFILE))["reactive_range"]
    assert row["project_value"] == pytest.approx(64.0 * math.tan(math.acos(0.95)), rel=1e-4)
    assert row["verdict"] == "pass"
    n.storage_units.at["bess_new", "p_nom"] = 10.0
    assert _rows(G.grid_readiness(d, n, PROFILE))["reactive_range"]["verdict"] == "warn"


def test_a_grid_former_on_pv_is_not_credited(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    n.storage_units.at["bess_new", "p_nom_extendable"] = False
    n.storage_units.at["bess_new", "p_nom"] = 0.0
    _edit_island(d, lambda raw: raw["units"]["rooftop_pv"].pop("qu_points") and raw["units"]["rooftop_pv"].update(
        {"control": "gfm_droop", "droop_pct": {"value": 4.0, "source": "assumed"},
         "q_droop_pct": {"value": 4.0, "source": "assumed"}, "tau_f_s": {"value": 0.1, "source": "assumed"},
         "i_max_pu": {"value": 1.2, "source": "assumed"}, "k_gfm_min": {"value": 1.0, "source": "assumed"}}))
    row = _rows(G.grid_readiness(d, n, PROFILE))["reactive_range"]
    assert row["project_value"] == 0.0 and row["verdict"] == "warn"


def test_no_frequency_service_is_a_warning(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")

    def gfl(raw):
        raw["units"]["bess_new"] = {"kind": "bess", "control": "gfl_pq",
                                    "pf_rated": {"value": 0.95, "source": "assumed"}}
    _edit_island(d, gfl)
    assert _rows(G.grid_readiness(d, n, PROFILE))["frequency_support"]["verdict"] == "warn"


def test_the_grid_former_applies_only_when_the_site_is_asked_to_island(tmp_path):
    d, n = _project(tmp_path, "eh_h2_hub")

    def no_former(raw):
        for name, u in raw["units"].items():
            if u["kind"] == "bess":
                raw["units"][name] = {"kind": "bess", "control": "gfl_pq",
                                      "pf_rated": {"value": 0.95, "source": "assumed"}}
    _edit_island(d, no_former)
    assert _rows(G.grid_readiness(d, n, PROFILE))["grid_former"]["verdict"] == "fail"
    (d / "island_config.json").unlink()
    row = _rows(G.grid_readiness(d, n, PROFILE))["grid_former"]
    assert row["verdict"] == "unknown" and "Not assessed" in row["note"]


@pytest.mark.parametrize("status, verdict", [(None, "unknown"), ("ok", "pass"),
                                             ("infeasible", "fail"), ("refused", "fail")])
def test_ride_through_reads_the_stored_island_study(tmp_path, status, verdict):
    d, n = _project(tmp_path, "eh_datacenter")
    if status is not None:
        (d / "campus_electrical").mkdir()
        (d / "campus_electrical" / "island_study.json").write_text(json.dumps(
            {"variants": {"baseline": {"status": "ok", "condition": "optimal"}, "ups_bridged": {
                "status": status, "condition": "optimal" if status == "ok" else status,
                "facts": {"critical_loads": ["it_load"], "missing": {}} if status == "ok" else None}}}))
    row = _rows(G.grid_readiness(d, n, PROFILE))["ride_through:ups_bridged"]
    assert row["verdict"] == verdict and row["assumed"]
    assert "600" in row["limit"]
    assert "'" not in row["limit"] and "\u201c" in row["limit"] and "ups_battery" not in row["limit"]


# ── LOLE ────────────────────────────────────────────────────────────────────


def _study(lole_h_per_year, ci, years=1.0, target=None):
    payload = {"lole_h_per_year": lole_h_per_year, "lole_ci": ci, "horizon_years": years}
    if target is not None:
        payload["target_lole_h"] = target
    return {"status": "done", "report": {"sections": {"certification": {"status": "ok",
                                                                        "payload": payload}}}}


@pytest.mark.parametrize("study, edited, verdict", [
    (None, None, "unknown"),
    (_study(1.0, [0.0, 2.0]), False, "pass"),
    (_study(1.0, [0.0, 4.0]), False, "warn"),        # inconclusive: the CI straddles the goal
    (_study(4.0, [3.5, 5.0]), False, "fail"),        # the CI's lower bound is above the goal
    (_study(1.0, []), False, "warn"),                # no CI: never a pass
    (_study(1.0, [0.0, 2.0]), True, "unknown"),      # stale: edited since the study
    (_study(1.0, [0.0, 2.0]), None, "unknown"),      # revision unknown
    (_study(1.0, [0.0, 4.0], years=2.0), False, "pass"),  # CI 4 h over 2 years = 2 h/yr
    (_study(1.0, [0.0, 2.0], years=0.0), False, "unknown"),
])
def test_the_lole_row(tmp_path, study, edited, verdict):
    d, n = _project(tmp_path, "eh_datacenter")
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=edited))["lole"]
    assert row["verdict"] == verdict and row["limit"] == 3.0 and row["unit"] == "h/yr"
    if verdict != "unknown":
        assert row["project_value"]["horizon_years"] == study["report"]["sections"]["certification"][
            "payload"]["horizon_years"]
    if edited:
        assert "Stale" in row["note"]


def test_the_lole_row_names_stored_groups_the_study_did_not_model(tmp_path):
    """DC chain 72 PR 1b: the row's verdict comes from the certification, so
    its note carries the certification's common-cause note; none, no note."""
    d, n = _project(tmp_path, "eh_datacenter")
    note = "1 common-cause group stored, not modelled here"
    plain = _study(1.0, [0.0, 2.0])
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=plain, study_edited=False))["lole"]
    assert "common-cause" not in row["note"]
    noted = _study(1.0, [0.0, 2.0])
    noted["report"]["sections"]["certification"]["payload"]["common_cause_note"] = note
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=noted, study_edited=False))["lole"]
    assert row["verdict"] == "pass" and note in row["note"]


def test_the_lole_row_says_how_the_batteries_count(tmp_path):
    """BATTERY-RELIEF-2: the figure carries the study's own note."""
    d, n = _project(tmp_path, "eh_datacenter")
    study = _study(1.0, [0.0, 2.0])
    study["report"]["sections"]["certification"]["payload"]["batteries"] = {"notes": ["“bess” is held."]}
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == "pass" and "“bess” is held." in row["note"]


@pytest.mark.parametrize("damaged", [3, "text", [3], *({"notes": x} for x in (3, [3], "text", {}, ["a", 1]))])
def test_the_lole_row_leaves_out_damaged_battery_notes(tmp_path, damaged):
    d, n = _project(tmp_path, "eh_datacenter")
    study = _study(1.0, [0.0, 2.0])
    clean = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    study["report"]["sections"]["certification"]["payload"]["batteries"] = damaged
    assert _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"] == clean


def test_the_period_count_is_whole(tmp_path):
    # DC COH 03: a horizon summed from snapshot weights reads 4, never 4.000000000000004.
    d, n = _project(tmp_path, "eh_datacenter")
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=_study(1.0, [0.0, 8.0], years=4.000000000000004),
                                 study_edited=False))["lole"]
    assert row["project_value"]["horizon_years"] == 4.0
    assert "over 4 modelled years" in row["note"]


def test_one_modelled_year_is_singular(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=_study(1.0, [0.0, 2.0]), study_edited=False))["lole"]
    assert "over 1 modelled year." in row["note"]


def test_the_lole_goal_is_the_one_the_study_certified_against(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=_study(1.0, [0.0, 2.0], target=1.5),
                                 study_edited=False))["lole"]
    assert row["limit"] == 1.5 and not row["assumed"] and row["verdict"] == "warn"
    assert "Scenarios" in row["source"]


def _held(study, **payload):
    study["report"]["sections"]["certification"]["payload"].update(payload)
    return study


_FB = {"pockets": [{"buses": ["it_bus"], "feeders": ["site_transformer"], "bound_h_per_year": 43.8}],
       "chained": [], "target_h_per_year": 3.0}


def test_a_certification_held_by_a_feeder_bound_never_reads_pass(tmp_path):
    # GK R1: the interval alone sits under the goal, but the certification
    # withheld the pass on the feeder's bound: the scorecard follows it.
    d, n = _project(tmp_path, "eh_datacenter")
    # The GK probe: the verdict and its feeder_bound alone, as a record without the bound figure.
    study = _held(_study(1.0, [0.0, 2.0], target=3.0), verdict="inconclusive", feeder_bound=_FB)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == "warn" and row["limit"] == 3.0
    # DC COH 03 (GK A 51, option B): the note names both measures, the expected
    # shortfall against the goal first, then the bound the study did not resolve.
    assert ("Expected shortfall 1 h/yr is within the 3 h/yr goal, with a CI of 0 to 2 h/yr. it_bus "
            "behind site_transformer could add up to 43.8 h/yr the study did not resolve.") in row["note"]
    assert "cut off" not in row["note"]


@pytest.mark.parametrize("bound, verdict", [(1.0, "pass"), (2.0, "warn")])
def test_the_feeder_bound_counts_toward_the_goal(tmp_path, bound, verdict):
    # No study goal (the template's 3 h/yr): CI upper 2 + bound ≤ 3 passes.
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(1.0, [0.0, 2.0]), critical_pocket_bound_h_per_year=bound)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == verdict


def test_a_chained_feeder_withholds_the_scorecards_pass(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(1.0, [0.0, 2.0]), critical_feeders=[
        {"name": "g", "model": "unsampled", "chained": True, "upper_bound": False}])
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == "warn" and "g" in row["note"]


def test_each_pocket_adds_its_own_bound_to_the_note(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    fb = {"pockets": [{"buses": ["bus_a"], "feeders": ["fa"], "bound_h_per_year": 2.0},
                      {"buses": ["bus_b"], "feeders": ["fb"], "bound_h_per_year": 5.0}], "chained": []}
    study = _held(_study(3.5, [3.2, 4.0]), verdict="inconclusive", feeder_bound=fb)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == "fail"
    assert ("Expected shortfall 3.5 h/yr is above the 3 h/yr goal, with a CI of 3.2 to 4 h/yr. bus_a behind fa could "
            "add up to 2 h/yr the study did not resolve. bus_b behind fb could add up to 5 h/yr") in row["note"]


def test_a_held_note_states_the_bound_once(tmp_path):
    # The pocket sentence carries the bound; the generic bound clause steps aside.
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(1.0, [0.0, 3.0], target=3.0), verdict="inconclusive", feeder_bound=_FB,
                  critical_pocket_bound_h_per_year=43.8)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == "warn" and row["note"].count("43.8") == 1
    # A CI upper bound at the goal is within it.
    assert "is within the 3 h/yr goal, with a CI of 0 to 3 h/yr" in row["note"]


@pytest.mark.parametrize("fb, words", [
    # A held record whose pockets are null (a chained-only bound) names no pocket and keeps the bound clause.
    ({"pockets": None, "chained": ["g"]}, "adds up to 43.8 h/yr to the upper bound"),
    # A pocket without a recorded bound has no number (GK A 52 N1); the total
    # the verdict used stays in the generic clause.
    ({"pockets": [{"buses": ["it_bus"], "feeders": ["f"]}], "chained": []},
     "it_bus behind f could add hours the study did not resolve, and its bound was not recorded"),
    ({"pockets": [{"buses": ["it_bus"], "feeders": ["f"], "bound_h_per_year": 41.0},
                  {"buses": ["bus_b"], "feeders": ["g"]}], "chained": []},
     "bus_b behind g could add hours the study did not resolve, and its bound was not recorded"),
])
def test_a_held_note_survives_a_sparse_feeder_bound(tmp_path, fb, words):
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(1.0, [0.0, 2.0]), verdict="inconclusive", feeder_bound=fb,
                  critical_pocket_bound_h_per_year=43.8)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == "warn" and words in row["note"]
    assert "adds up to 43.8 h/yr to the upper bound" in row["note"] and "0 h/yr" not in row["note"]


def test_a_lower_bound_at_the_goal_reads_around_not_above(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(3.5, [3.0, 4.0]), verdict="inconclusive", feeder_bound=_FB)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert "is around the 3 h/yr goal, with a CI of 3 to 4 h/yr" in row["note"]


def test_a_straddling_interval_reads_around_the_goal(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(2.0, [1.0, 4.0]), verdict="inconclusive", feeder_bound=_FB)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == "warn" and "is around the 3 h/yr goal, with a CI of 1 to 4 h/yr" in row["note"]


def test_a_bound_never_turns_the_row_into_a_fail(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(1.0, [0.0, 2.0]), critical_pocket_bound_h_per_year=8760.0)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == "warn"


@pytest.mark.parametrize("payload", [
    {"critical_feeders": [{"name": "g", "model": "unsampled", "chained": True, "upper_bound": False}]},
    {"verdict": "fail"},
    {"verdict": "inconclusive", "feeder_bound": _FB},
])
def test_a_fail_stays_a_fail_whatever_held_the_pass(tmp_path, payload):
    # CI lower 4 > the 3 h/yr goal: the chained and withheld-verdict guards
    # only stop a pass, they never soften a fail to a warn.
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(5.0, [4.0, 6.0]), **payload)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == "fail"


def test_a_composed_feeder_row_does_not_withhold_the_pass(tmp_path):
    # Only a row flagged ``chained`` withholds the pass; a composed feeder's
    # hours are already in the certified interval.
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(1.0, [0.0, 2.0]), critical_feeders=[
        {"name": "c", "model": "composed", "chained": False, "upper_bound": False}])
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == "pass"


def test_a_lower_bound_exactly_at_the_goal_is_not_a_fail(tmp_path):
    # fail needs the CI lower bound above the 3 h/yr goal, not at it.
    d, n = _project(tmp_path, "eh_datacenter")
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=_study(3.5, [3.0, 4.0]),
                                 study_edited=False))["lole"]
    assert row["verdict"] == "warn"


@pytest.mark.parametrize("payload", [
    {"verdict": "inconclusive", "feeder_bound": None},
    {"verdict": "pass", "feeder_bound": _FB},
])
def test_the_feeder_text_comes_only_with_a_bound_held_verdict(tmp_path, payload):
    # A plain-CI inconclusive has no feeder_bound, and a stale feeder_bound
    # beside a pass names nothing: the pocket text needs both.
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(1.0, [0.0, 2.0]), **payload)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert "could be cut off" not in row["note"]


def test_the_h2_hub_sets_no_lole_goal(tmp_path):
    d, n = _project(tmp_path, "eh_h2_hub")
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=_study(1.0, [0.0, 2.0]),
                                 study_edited=False))["lole"]
    assert row["verdict"] == "unknown" and row["limit"] is None


# ── the route and the copilot tool ──────────────────────────────────────────


@pytest.fixture
def hub(_auth_db, seeded_identity):
    from db.models import User
    from services import project_registry

    _engine, session_local = _auth_db
    with session_local() as db:
        user = db.get(User, seeded_identity["user_id"])
        project = project_registry.create_root(db, user, "Readiness Hub")
        d = project_registry.ensure_project_dir(project)
        T.BUILDERS["eh_datacenter"]().export_to_netcdf(str(d / "network.nc"))
        T.write_sidecars(d, "eh_datacenter")
        yield project


def test_the_route_serves_the_scorecard(client, hub):
    r = client.get("/api/campus-electrical/Readiness Hub/grid-readiness")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["profile"]["id"] == "eu_rfg_dcc_ce" and body["template_id"] == "eh_datacenter"
    assert {"scr", "ramp_rate", "lole"} <= {row["id"] for row in body["rows"]}
    r = client.get("/api/campus-electrical/Readiness Hub/grid-readiness",
                   params={"profile": "generic_assumed"})
    assert r.status_code == 200 and r.json()["profile"]["id"] == "generic_assumed"
    r = client.get("/api/campus-electrical/Readiness Hub/grid-readiness", params={"profile": "nope"})
    assert r.status_code == 422
    assert r.json()["detail"]["error_kind"] == "unknown_grid_code_profile"


def test_the_copilot_tool_is_a_read_service_call(hub, monkeypatch):
    from services import chat_tools
    from services.chat_tools_schema import TOOL_ROUTES, TOOLS, safety_tier_for

    assert "campus_grid_readiness" in {t["name"] for t in TOOLS}
    assert TOOL_ROUTES["campus_grid_readiness"] == ["_service_call_"]
    assert safety_tier_for("campus_grid_readiness") == "read"
    desc = next(t["description"] for t in TOOLS if t["name"] == "campus_grid_readiness")
    assert "never a pass" in desc and "assumed" in desc
    calls = []
    monkeypatch.setattr(G, "grid_readiness_for", lambda p, prof: calls.append((p.name, prof)) or {"ok": 1})
    assert chat_tools.DISPATCHERS["campus_grid_readiness"](project_id="Readiness Hub",
                                                    profile="generic_assumed") == {"ok": 1}
    assert calls == [("Readiness Hub", "generic_assumed")]


RAW_IDS = ("eh_", "/api/", "p_max_pu", "p_nom", "island_config", "sidecar", "dc_load", "ups_bridged",
           "IBR", "pf_rated", "offered_services", "gridspine", "rvc_limit_pct", "q_range_demand",
           "eu_rfg_dcc_ce", "generic_assumed", "DC 0", "has_grid_former", "_mva")


@pytest.mark.parametrize("tid, dc_load", [(t, None) for t in TIDS] + [(t, {}) for t in DC_IDS])
def test_the_panel_text_is_in_plain_words(tmp_path, tid, dc_load):
    """What the panel and the report show (requirement, limit, project value,
    source, note) carries no attribute ids, file names, API paths, profile or
    scenario ids (UX review, checklist 6.9). Asset names are the user's own and
    stay. An unknown row's note, shown first, starts as a sentence."""
    d, n = _project(tmp_path, tid, dc_load=dc_load)
    (d / "campus_electrical").mkdir()
    (d / "campus_electrical" / "island_study.json").write_text(json.dumps(
        {"variants": {"ups_bridged": {"status": "infeasible"}, "seamless": {"status": "ok"}}}))
    for r in G.grid_readiness(d, n, PROFILE)["rows"]:
        text = " ".join(str(r[k]) for k in ("requirement", "limit", "project_value", "source", "note")
                        if r[k] is not None)
        text += " " + str((r.get("after_battery") or {}).get("note", ""))     # DC 03
        for word in RAW_IDS:
            assert word not in text, (r["id"], word, text)
        if r["verdict"] == "unknown":
            assert r["note"][0].isupper(), (r["id"], r["note"])


# ── after mitigation (DC 03) ────────────────────────────────────────────────


def _envelope_rows(tmp_path, tid="eh_datacenter", dc_load=None, edit=None):
    d, n = _project(tmp_path, tid, dc_load=dc_load)
    if edit:
        edit(n)
    out = G.grid_readiness(d, n, PROFILE)
    return out, {k: v for k, v in _rows(out).items() if k in G._AFTER_IDS}


def test_the_campus_ups_walks_the_step_in_too_fast_for_the_ramp_limit(tmp_path):
    """The 40 MW / 10 MWh UPS keeps 34.5 MW × 600 s = 5.75 MWh for its bridge
    and carries the whole 23.4 MW step, but its rectifier walks it onto the
    grid over 15 s: 23.4·60/15 = 93.6 MW/min, above the 4 MW/min limit. The
    voltage change and the oscillation pass after it. The rows' own
    verdicts stay before mitigation."""
    out, rows = _envelope_rows(tmp_path, dc_load={})
    assert {k: r["verdict"] for k, r in rows.items()} == {
        "ramp_rate": "fail", "oscillation": "fail", "rapid_voltage_change": "warn"}
    ramp = rows["ramp_rate"]["after_battery"]
    assert ramp["value"] == pytest.approx(93.6) and ramp["verdict"] == "fail"
    assert "walks 23.4 MW in over 15 s" in ramp["note"]
    assert rows["oscillation"]["after_battery"]["value"] == 0.0
    # AS-16: the battery takes P only; the reactive swing 0.1·23.4 = 2.34 Mvar stays:
    # d = 0.970143·2.34/2.5 = 0.90805 %, bound 2.34/2.5 = 0.936 %, both under 3 %.
    assert rows["rapid_voltage_change"]["after_battery"]["value"] == pytest.approx(0.9081, abs=5e-5)
    assert rows["oscillation"]["after_battery"]["verdict"] == "pass"
    assert rows["rapid_voltage_change"]["after_battery"]["verdict"] == "pass"
    assert rows["ramp_rate"]["after_battery"]["units"] == ["ups_battery"]
    assert "before mitigation" in rows["ramp_rate"]["note"]
    assert out["summary"]["pass_after_mitigation"] == 2
    assert out["summary"]["red_flags"] == 4                         # before mitigation: ramp, oscillation, RVC and the envelope flicker


def test_a_small_ups_covers_part_of_the_step(tmp_path):
    """A 10 MW UPS walks 10 of the 23.4 MW in over 15 s (40 MW/min); the
    other 13.4 MW reach the grid at the envelope's rate, so the ramp fails and
    the voltage change warns after it."""
    def shrink(n):
        n.storage_units.at["ups_battery", "p_nom"] = 10.0
        n.storage_units.at["ups_battery", "max_hours"] = 2.0
    _, rows = _envelope_rows(tmp_path, dc_load={}, edit=shrink)
    rvc = rows["rapid_voltage_change"]["after_battery"]
    # AS-16: d = (0.242536·13.4 + 0.970143·2.34)/2.5 = 2.2081 % passes only at the assumed X/R 4;
    # the bound √(13.4² + 2.34²)/2.5 = 13.6028/2.5 = 5.4411 % decides.
    assert rvc["value"] == pytest.approx(5.4411, rel=1e-4)
    assert rvc["verdict"] == "warn" and "the voltage form at the assumed X/R 4 passes" in rvc["note"]
    ramp = rows["ramp_rate"]["after_battery"]
    assert ramp["value"] == pytest.approx(40.0 + 13.4 / 23.4 * 1404.0, rel=1e-6)
    assert ramp["verdict"] == "fail"


def test_without_a_battery_or_ups_there_is_no_after_value(tmp_path):
    def drop(n):
        n.remove("StorageUnit", "ups_battery")
    out, rows = _envelope_rows(tmp_path, dc_load={}, edit=drop)
    assert not any("after_battery" in r for r in rows.values())
    assert out["summary"]["pass_after_mitigation"] == 0


@pytest.mark.parametrize("tid", TIDS)
def test_without_the_ai_profile_there_is_no_after_value(tmp_path, tid):
    _, rows = _envelope_rows(tmp_path, tid)
    assert not any("after_battery" in r for r in rows.values())


def test_the_after_value_names_each_unit_its_kind_latency_and_asset(tmp_path):
    _, rows = _envelope_rows(tmp_path, dc_load={})
    (u,) = rows["ramp_rate"]["after_battery"]["unit_detail"]
    assert u == {"unit": "ups_battery", "kind": "ups", "latency_s": None, "walk_in_s": 15.0,
                 "basis": "UPS, walks in over 15 s",
                 "target": {"section": "assets", "panel": None, "component": "StorageUnit",
                            "entity": "ups_battery", "field": None}}
    assert "“UPS battery” walks in over 15 s (UPS, assumed)" in rows["ramp_rate"]["after_battery"]["note"]


def test_the_counts_read_the_row_verdict_never_the_after_value(tmp_path):
    out, _ = _envelope_rows(tmp_path, dc_load={})
    counts = {v: sum(r["verdict"] == v for r in out["rows"]) for v in G.VERDICTS}
    assert {v: out["summary"][v] for v in G.VERDICTS} == counts
    assert out["summary"]["red_flags"] == counts["fail"] + counts["warn"]


def test_the_after_value_survives_every_consumer(tmp_path, monkeypatch):
    """The key round-trips through JSON (the route and the assistant tool
    return the dict as is), the assistant tool's dispatcher and the report
    chapter, which reads the rows it lists and ignores the rest."""
    from services import chat_tools
    from services.reports import chapters as C

    out, rows = _envelope_rows(tmp_path, dc_load={})
    back = json.loads(json.dumps(out))
    assert back["rows"] == out["rows"] and "after_battery" in _rows(back)["ramp_rate"]
    monkeypatch.setattr(G, "grid_readiness_for", lambda p, prof: out)
    monkeypatch.setattr(chat_tools, "_acting", lambda: __import__("contextlib").nullcontext((None, None)))
    monkeypatch.setattr(chat_tools, "_gridspine_project", lambda db, user, pid: pid)
    assert chat_tools.DISPATCHERS["campus_grid_readiness"](project_id="p") is out
    payload = C.grid_readiness_payload(out)
    assert [r["verdict"] for r in payload["rows"]] == [r["verdict"] for r in out["rows"]]
    C.grid_readiness_table(payload, "/sections/grid_readiness/payload")
    C.grid_readiness_disclosures(payload)


# ── two-tier rapid voltage change and RMS-study wording (DC 10a) ───────────


def _two_tier_profile(tmp_path, infrequent_pct):
    """A project profile: the EU one plus an infrequent RVC tier (generic value)."""
    from gridspine.templates.grid_codes import load_grid_code

    p = load_grid_code(PROFILE, raw=True)
    p["rvc_limit_infrequent_pct"] = {"value": infrequent_pct, "clause": "generic test clause", "source": "code"}
    d = tmp_path / "codes"
    d.mkdir()
    (d / "two_tier.yaml").write_text(json.dumps(p))
    return d


def test_without_an_infrequent_tier_its_row_is_unknown_with_no_limit_set(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    row = _rows(G.grid_readiness(d, n, PROFILE))["rapid_voltage_change_infrequent"]
    assert row["verdict"] == "unknown" and row["limit"] is None and row["project_value"] is None
    assert "no limit set" in row["note"].lower()


@pytest.mark.parametrize("pct, verdict", [(100.0, "pass"), (5.0, "warn")])
def test_the_infrequent_tier_is_the_connection_over_the_fault_level(tmp_path, pct, verdict):
    d, n = _project(tmp_path, "eh_datacenter")
    out = G.grid_readiness(d, n, "two_tier", profile_dirs=(_two_tier_profile(tmp_path, pct),))
    rows = _rows(out)
    row = rows["rapid_voltage_change_infrequent"]
    conn = sum(float(n.links.at[link, "p_nom"]) for link in SP.import_links(n))
    assert conn / 250.0 * 100.0 > 5.0                                     # so the 5 % tier warns
    assert row["project_value"] == pytest.approx(conn / 250.0 * 100.0, rel=1e-4)    # Sk 250 MVA
    assert row["verdict"] == verdict and row["limit"] == pct
    assert "connection capacity / fault level × 100" in row["note"]
    # the frequent tier is the profile's rvc_limit_pct, unchanged
    assert rows["rapid_voltage_change"]["limit"] == 3.0


def test_the_dynamic_requirements_need_an_rms_study(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter")
    dyn = [r for r in G.grid_readiness(d, n, PROFILE)["rows"] if r["id"].startswith("dynamic:")]
    assert dyn and all(r["note"].startswith("Needs an RMS study") and r["verdict"] == "unknown" for r in dyn)


# ── harmonic voltage distortion (grid-to-process issue 17) ─────────────────


def _harmonic_site(source="6-pulse", rated=20.0, sk=1400.0, spectrum=""):
    """A grid PoC feeding one process unit, a compressor drive."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-07-01", periods=2, freq="h"))
    n.add("Bus", "grid", v_nom=110.0)
    n.add("Bus", "mv", v_nom=20.0)
    n.add("Bus", "nh3", carrier="NH3")
    n.add("Generator", "grid_supply", bus="grid", carrier="grid", p_nom=500.0, marginal_cost=50.0)
    n.add("Link", "grid_import", bus0="grid", bus1="mv", p_nom=60.0, efficiency=0.99)
    n.add("Link", "compressor", bus0="mv", bus1="nh3", p_nom=5.0)
    n.add("Load", "nh3_offtake", bus="nh3", p_set=4.0)
    n.buses["eh_poc"] = [True, False, False]
    n.buses["eh_sk_mva"] = [sk, math.nan, math.nan]
    n.links["eh_process"] = [False, True]
    n.links["rated_mva"] = [math.nan, rated]
    n.links["harmonic_source"] = ["", source]
    n.links["harmonic_spectrum"] = ["", spectrum]
    return n


def _harmonic_row_of(tmp_path, n, profile=PROFILE, **kw):
    return _rows(G.grid_readiness(tmp_path, n, profile, **kw))["harmonic_distortion"]


def test_without_a_harmonic_limit_the_row_is_unknown(tmp_path):
    from gridspine.templates.grid_codes import load_grid_code

    p = load_grid_code(PROFILE, raw=True)
    p.pop("thd_limit_pct")
    p.pop("harmonic_limits_pct")
    codes = tmp_path / "codes"
    codes.mkdir()
    (codes / "no_harmonics.yaml").write_text(json.dumps(p))
    row = _harmonic_row_of(tmp_path, _harmonic_site(), "no_harmonics", profile_dirs=(codes,))
    assert row["verdict"] == "unknown" and row["limit"] is None and row["project_value"] is None
    assert row["note"] == "The grid code sets no harmonic limit."
    assert row["section"] == "assets"


def test_without_a_process_unit_the_row_is_unknown(tmp_path):
    n = _harmonic_site()
    n.remove("Link", "compressor")
    row = _harmonic_row_of(tmp_path, n)
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert "No load, generator, battery or process unit" in row["note"] and row["target"]["field"] == "eh_process"


@pytest.mark.parametrize("source, spectrum, field", [("12-pulse", "5:abc", "harmonic_spectrum"),
                                                      ("24-pulse", "", "harmonic_source")])
def test_an_invalid_stored_unit_input_makes_the_row_unknown(tmp_path, source, spectrum, field):
    # A malformed stored value must not take the whole scorecard down with it.
    row = _harmonic_row_of(tmp_path, _harmonic_site(source=source, spectrum=spectrum))
    assert row["verdict"] == "unknown" and row["assumed"] and row["project_value"] is None
    assert row["note"].startswith("Link compressor: Harmonic ")
    assert row["target"]["field"] == field and row["target"]["entity"] == "compressor"


def test_without_a_fault_level_the_row_is_unknown(tmp_path):
    row = _harmonic_row_of(tmp_path, _harmonic_site(sk=math.nan))
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert "No short-circuit level" in row["note"] and row["target"]["field"] == "eh_sk_mva"


@pytest.mark.parametrize("source, verdict, failing", [("6-pulse", "warn", [5]), ("12-pulse", "pass", [])])
def test_a_six_pulse_drive_warns_where_a_twelve_pulse_passes(tmp_path, source, verdict, failing):
    row = _harmonic_row_of(tmp_path, _harmonic_site(source))
    assert row["verdict"] == verdict and row["harmonics"]["failing_orders"] == failing
    assert row["limit"] == 3.0 and row["unit"] == "% THD"                  # the profile's THD limit
    assert row["project_value"] == row["harmonics"]["thd_pct"]
    assert row["section"] == "assets" and row["target"]["entity"] == "compressor"


def test_a_demo_spectrum_makes_the_row_assumed_and_says_so(tmp_path):
    row = _harmonic_row_of(tmp_path, _harmonic_site("12-pulse"))
    assert row["assumed"] is True and row["harmonics"]["demo_spectrum_units"] == ["Link compressor"]
    assert "demo default spectrum for link compressor" in row["note"].lower()
    assert "a screening estimate" in row["note"].lower()
    assert row["target"]["field"] == "harmonic_spectrum"


def test_a_vendor_spectrum_or_a_linear_unit_is_no_demo(tmp_path):
    for source, spectrum in (("6-pulse", "5:20,7:14"), ("linear", "")):
        row = _harmonic_row_of(tmp_path, _harmonic_site(source, spectrum=spectrum))
        assert row["harmonics"]["demo_spectrum_units"] == [] and "demo" not in row["note"]


def test_a_unit_without_its_rating_blocks_a_pass(tmp_path):
    row = _harmonic_row_of(tmp_path, _harmonic_site("12-pulse", rated=math.nan))
    assert row["verdict"] == "unknown" and row["harmonics"]["no_input_units"] == ["Link compressor"]
    assert row["target"] == {**row["target"], "entity": "compressor", "field": "rated_mva"}


def test_the_row_equals_the_campus_studys_harmonic_csv(tmp_path):
    """The scorecard and ``campus_harmonics.csv`` read the same S_k and limits on a
    single-PoC network-produced campus, so their THD and worst order agree."""
    from gridspine.drivers.campus_study import (
        HARMONICS_CSV, SK_FROM_NETWORK, draft_from_project, harmonics_campus, prepare_campus)

    n = _harmonic_site()
    n.optimize(solver_name="highs")
    path = tmp_path / "network.nc"
    n.export_to_netcdf(str(path))
    prepare_campus(tmp_path / "run", draft_from_project(path).spec, path)
    harmonics_campus(tmp_path / "run", PROFILE)
    poc = pd.read_csv(tmp_path / "run" / HARMONICS_CSV).query("level == 'poc'").iloc[0]
    assert poc["sk_mva_source"] == SK_FROM_NETWORK
    row = _harmonic_row_of(tmp_path, pypsa.Network(str(path)))
    assert row["harmonics"]["thd_pct"] == pytest.approx(poc["thd_pct"], rel=1e-9)
    assert row["harmonics"]["worst_u_h_pct"] == pytest.approx(poc["worst_u_h_pct"], rel=1e-9)
    assert row["project_value"] == pytest.approx(poc["thd_pct"], rel=1e-9)


# ── flicker severity (grid-to-process issue 17, PR 2) ───────────────────────


def _flicker_site(step=20.0, rate=2.0, sk=1000.0):
    """A grid PoC feeding one process unit, a burst-fired heater."""
    n = _harmonic_site(source="burst", sk=sk)
    n.links["flicker_step_mva"] = [math.nan, step]
    n.links["flicker_changes_per_min"] = [math.nan, rate]
    return n


def _flicker_row_of(tmp_path, n, profile=PROFILE, **kw):
    return _rows(G.grid_readiness(tmp_path, n, profile, **kw))["flicker"]


def _profile_without(tmp_path, *keys):
    from gridspine.templates.grid_codes import load_grid_code

    p = load_grid_code(PROFILE, raw=True)
    for k in keys:
        p.pop(k)
    codes = tmp_path / "codes"
    codes.mkdir(exist_ok=True)
    name = "no_" + "_".join(keys)
    (codes / f"{name}.yaml").write_text(json.dumps(p))
    return name, (codes,)


def test_current_distortion_then_flicker_follow_the_harmonic_row(tmp_path):
    """Current distortion sits with voltage distortion (UX placement), flicker after both."""
    ids = [r["id"] for r in G.grid_readiness(tmp_path, _flicker_site(), PROFILE)["rows"]]
    h = ids.index("harmonic_distortion")
    assert ids[h + 1:h + 3] == ["current_distortion", "flicker"]


def test_without_a_flicker_limit_the_row_is_unknown(tmp_path):
    name, dirs = _profile_without(tmp_path, "pst_limit", "plt_limit")
    row = _flicker_row_of(tmp_path, _flicker_site(), name, profile_dirs=dirs)
    assert row["verdict"] == "unknown" and row["limit"] is None and row["project_value"] is None
    assert row["note"] == "The grid code sets no flicker limit." and row["section"] == "assets"


def test_a_burst_heater_over_the_limit_warns(tmp_path):
    row = _flicker_row_of(tmp_path, _flicker_site())
    # Plt equals Pst, so the demo Plt 0.6 binds before Pst 0.8 and the row shows Plt.
    assert row["verdict"] == "warn" and row["limit"] == 0.6 and row["unit"] == "Plt"
    assert row["project_value"] == pytest.approx(0.8963, abs=1e-4) == row["flicker"]["plt"]
    assert "Plt binds" in row["note"] and "alpha 3" in row["note"]
    assert row["source"].count("61000-3-7") == 2 and "Pst: " in row["source"] and "; Plt: " in row["source"]
    assert "c factor" in row["note"] and row["assumed"] is True
    assert row["target"] == {**row["target"], "entity": "compressor", "field": "flicker_step_mva"}


@pytest.mark.parametrize("step, rate", [(10.0, 2.0), (20.0, 0.5), (0.0, 2.0)])
def test_a_smaller_step_a_lower_rate_or_a_steady_load_passes(tmp_path, step, rate):
    assert _flicker_row_of(tmp_path, _flicker_site(step, rate))["verdict"] == "pass"


def test_doubling_the_fault_level_halves_the_rows_pst(tmp_path):
    a = _flicker_row_of(tmp_path, _flicker_site(sk=1000.0))["project_value"]
    b = _flicker_row_of(tmp_path, _flicker_site(sk=2000.0))["project_value"]
    assert abs(b - a / 2) < 1e-9


@pytest.mark.parametrize("step, rate, field, note", [
    (math.nan, 2.0, "flicker_step_mva", "compressor: Largest power step is not set"),
    (20.0, math.nan, "flicker_changes_per_min", "compressor: Changes per minute is not set"),
    (math.nan, math.nan, "flicker_step_mva", "compressor: Largest power step and Changes per minute are not set"),
])
def test_a_unit_without_its_flicker_inputs_blocks_a_pass(tmp_path, step, rate, field, note):
    row = _flicker_row_of(tmp_path, _flicker_site(step, rate))
    assert row["verdict"] == "unknown" and row["project_value"] is None
    assert row["note"].startswith(note) and row["flicker"]["no_input_units"] == ["compressor"]
    assert "binds" not in row["note"]                   # no Pst computed, so no limit binds
    assert row["target"] == {**row["target"], "entity": "compressor", "field": field}


def test_a_unit_outside_the_analytic_method_is_unknown_never_pass(tmp_path):
    row = _flicker_row_of(tmp_path, _flicker_site(step=1.0, rate=120.0))
    assert row["verdict"] == "unknown" and "flicker-meter study" in row["note"]
    assert row["target"]["field"] == "flicker_changes_per_min"


def test_a_negative_stored_input_makes_the_row_unknown(tmp_path):
    row = _flicker_row_of(tmp_path, _flicker_site(step=-1.0))
    assert row["verdict"] == "unknown" and row["note"] == "compressor: Largest power step must be 0 or more, got -1."
    assert row["target"] == {**row["target"], "entity": "compressor", "field": "flicker_step_mva"}


def test_without_a_fault_level_the_flicker_row_is_unknown(tmp_path):
    row = _flicker_row_of(tmp_path, _flicker_site(sk=math.nan))
    assert row["verdict"] == "unknown" and row["target"]["field"] == "eh_sk_mva"
    assert row["note"] == "No short-circuit level at the point of connection."


def test_without_a_process_unit_the_flicker_row_is_unknown(tmp_path):
    n = _flicker_site()
    n.links["eh_process"] = [False, False]
    n.links["flicker_step_mva"] = [math.nan, math.nan]
    row = _flicker_row_of(tmp_path, n)
    assert row["verdict"] == "unknown" and "No process unit" in row["note"]
    assert row["target"]["field"] == "eh_process"


def test_with_only_a_plt_limit_the_row_says_so(tmp_path):
    name, dirs = _profile_without(tmp_path, "pst_limit")
    row = _flicker_row_of(tmp_path, _flicker_site(step=15.0), name, profile_dirs=dirs)
    assert row["unit"] == "Plt" and row["limit"] == 0.6 and row["verdict"] == "warn"
    assert "judged on plt only: the grid code sets no pst limit" in row["note"].lower()


def test_the_flicker_row_equals_the_campus_studys_flicker_csv(tmp_path):
    from gridspine.drivers.campus_study import FLICKER_CSV, draft_from_project, flicker_campus, prepare_campus

    n = _flicker_site()
    n.optimize(solver_name="highs")
    path = tmp_path / "network.nc"
    n.export_to_netcdf(str(path))
    prepare_campus(tmp_path / "run", draft_from_project(path).spec, path)
    flicker_campus(tmp_path / "run", PROFILE)
    poc = pd.read_csv(tmp_path / "run" / FLICKER_CSV).query("level == 'poc'").iloc[0]
    row = _flicker_row_of(tmp_path, pypsa.Network(str(path)))
    assert row["project_value"] == pytest.approx(poc["pst"], rel=1e-9)


def test_a_yes_flagged_process_unit_is_in_the_rapid_voltage_change_screen():
    import pandas as pd

    links = pd.DataFrame({"eh_process": ["yes", "True", "no", ""]}, index=list("abcd"))
    assert G._process_units(links) == ["a", "b"]
    assert G._process_units(None) == [] and G._process_units(links.drop(columns="eh_process")) == []


def test_without_gridspine_there_are_no_process_units_to_screen(monkeypatch):
    import sys

    import pandas as pd

    monkeypatch.setitem(sys.modules, "gridspine.drivers.process_chain", None)  # makes the import raise
    links = pd.DataFrame({"eh_process": ["yes", True]}, index=["a", "b"])
    assert G._process_units(links) == []


@pytest.mark.parametrize("tid", tuple(T.BUILDERS))
def test_ai_training_wording_is_only_on_the_data_centre_templates(tmp_path, tid):
    """Issue 28: the AI-training phrase is a data-centre one; no other shipped template's rows carry it."""
    d, n = _project(tmp_path, tid)
    text = json.dumps(G.grid_readiness(d, n, PROFILE))
    assert ("AI-training" in text) == (tid in DC_IDS), tid


# ── DC 05: the load is named by the stored workload kind ────────────────────


def test_an_inference_project_reads_inference_load_not_ai_training(tmp_path):
    """The words follow ``dc_load.spec.utilisation``, on the rows and as the
    scorecard's ``load_words`` (what the report reads)."""
    d, n = _project(tmp_path, "eh_datacenter", dc_load={"utilisation": "inference"})
    meta = json.loads((d / "eh_template.json").read_text())
    meta["dc_load"].pop("envelope", None)
    (d / "eh_template.json").write_text(json.dumps(meta))
    out = G.grid_readiness(d, n, PROFILE)
    rows = _rows(out)
    assert out["load_words"] == "inference load"
    assert rows["rapid_voltage_change"]["requirement"] == "Rapid voltage change at the PoC on the inference load step"
    assert rows["ramp_rate"]["note"].startswith("No inference load profile on this project")
    # The in-hour peak note keeps its training-share uplift (05a/05b), so it is not reworded here.
    assert not [k for k, r in rows.items() if "AI-training" in json.dumps(r) and not k.startswith("energization_peak:")]


def test_an_ai_training_project_keeps_its_words_and_report_key(tmp_path):
    """The full RVC row equals the golden (only its note moved, to sentences, DC 05d),
    and there is no ``load_words`` key."""
    d, n = _project(tmp_path, "eh_datacenter", dc_load={"utilisation": "ai_training"})
    out = G.grid_readiness(d, n, PROFILE)
    assert "load_words" not in out
    golden = json.loads((pathlib.Path(__file__).parent / "golden" / "dc05_ai_training_rvc_row.json").read_text())
    assert json.loads(json.dumps(_rows(out)["rapid_voltage_change"])) == golden


def test_an_unreadable_spec_keeps_the_template_words(tmp_path):
    d, n = _project(tmp_path, "eh_datacenter", dc_load={"utilisation": "inference"})
    meta = json.loads((d / "eh_template.json").read_text())
    meta["dc_load"]["spec"]["pue_at_design"] = "not a number"
    (d / "eh_template.json").write_text(json.dumps(meta))
    out = G.grid_readiness(d, n, PROFILE)
    assert "load_words" not in out
    assert _rows(out)["rapid_voltage_change"]["requirement"].endswith("on the AI-training load step")


def test_a_non_dc_template_reports_site_load(tmp_path):
    d, n = _project(tmp_path, next(t for t in TIDS if t not in DC_IDS))
    assert G.grid_readiness(d, n, PROFILE)["load_words"] == "site load"


def test_each_kind_reads_as_the_workload_select_words():
    """The scorecard's kind words are the form's Workload labels, lowercased;
    AI training keeps its hyphenated "AI-training load" (byte-identical) and
    flat drops the kind, since a flat load has no step of its own."""
    from typing import get_args
    import re
    from models.flex_archetypes import UtilisationKind
    ts = (pathlib.Path(__file__).resolve().parents[2]
          / "frontend/src/pages/hubDesign/dcLoadForm.ts").read_text()
    block = ts.split("export const UTILISATION_OPTIONS")[1].split("]\n")[0]
    labels = dict(re.findall(r"\['(\w+)', '([^']+)'\]", block))
    assert sorted(labels) == sorted(get_args(UtilisationKind)) == sorted(G._KIND_WORDS)
    expected = {k: f"{v.lower()} load" for k, v in labels.items()}
    expected.update(ai_training="AI-training load", flat="load")
    assert G._KIND_WORDS == expected


def test_requirement_names_cite_trgc_numbers_only_under_the_trgc_process(tmp_path):
    """Under RfG/DCC the names carry no TRGC clause numbers; under a ``process: trgc`` code they do."""
    d, n = _project(tmp_path, TIDS[0])
    eu = [r["requirement"] for r in G.grid_readiness(d, n, PROFILE)["rows"]]
    assert eu and not [x for x in eu if "TRGC" in x]
    sagc = [r["requirement"] for r in G.grid_readiness(d, n, "sagc_assumed")["rows"]]
    assert any("(TRGC 15)" in x for x in sagc) and any("(TRGC 19)" in x for x in sagc)


_SAMPLED = [{"name": "site_transformer", "model": "sampled", "buses": ["it_bus"],
             "upper_bound": False, "chained": False}]


@pytest.mark.parametrize("ci, verdict", [([0.0, 2.0], "pass"), ([3.5, 5.0], "fail")])
def test_a_sampled_feeder_leaves_one_measure_on_the_lole_row(tmp_path, ci, verdict):
    # DC COH 28 (issue 28): the feeder's outage is in the MC's expected value
    # and CI, so no bound is added and no unresolved hours are named.
    d, n = _project(tmp_path, "eh_datacenter")
    study = _held(_study(sum(ci) / 2, ci, target=3.0), verdict=verdict,
                  critical_feeders=_SAMPLED, feeder_bound=None,
                  critical_pocket_bound_h_per_year=None)
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == verdict
    assert "did not resolve" not in row["note"] and "adds up to" not in row["note"]


def test_the_lole_row_names_stored_windows_the_study_did_not_model(tmp_path):
    """DC chain 72 PR 2b: the same for the certification's maintenance note,
    beside the common-cause one when both are stored."""
    d, n = _project(tmp_path, "eh_datacenter")
    note = "2 maintenance windows stored, not modelled here"
    plain = _study(1.0, [0.0, 2.0])
    base = _rows(G.grid_readiness(d, n, PROFILE, eh_study=plain, study_edited=False))["lole"]
    assert "maintenance" not in base["note"]
    noted = _study(1.0, [0.0, 2.0])
    payload = noted["report"]["sections"]["certification"]["payload"]
    payload["maintenance_note"] = note
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=noted, study_edited=False))["lole"]
    assert note in row["note"]
    # GK A (56) G6: only the why-text moves; the verdict is the same.
    assert {k: v for k, v in row.items() if k != "note"} == {
        k: v for k, v in base.items() if k != "note"
    }
    payload["common_cause_note"] = "1 common-cause group stored, not modelled here"
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=noted, study_edited=False))["lole"]
    cc = row["note"].index("1 common-cause group stored, not modelled here")
    assert cc < row["note"].index(note)


@pytest.mark.parametrize("staged", [False, True])
def test_a_missed_goals_range_has_no_upper_end(tmp_path, staged):
    """E4-32: a fail on the lower end, and a row that JSON can carry; without a goal block it is no range at all."""
    d, n = _project(tmp_path, "eh_datacenter")
    study = _study(4.0, [35.0, None], years=10.0)
    payload = study["report"]["sections"]["certification"]["payload"]
    payload.update(verdict="fail", goal={"verdict": "miss"})
    if staged:
        stage = {"period": "2030", "years": 10.0, "lole_h_per_year": 4.0, "lole_ci_h_per_year": [3.5, None], "verdict": "fail"}
        payload.update(stages=[stage], worst_stage=stage)

    def row():
        return _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]

    assert row()["verdict"] == "fail"
    assert row()["project_value"]["ci_h_per_year"] == [3.5, None]
    if not staged:
        del payload["goal"]
        assert row()["verdict"] == "warn" and row()["project_value"]["ci_h_per_year"] is None


@pytest.mark.parametrize("late, verdict", [((4.38, 4.2, 4.6), "fail"), ((2.8, 2.5, 3.2), "warn"), ((2.0, 1.8, 2.2), "pass")])
def test_lole_row_judges_a_staged_plan_on_its_worst_period(tmp_path, late, verdict):
    """E4-11: the average of 2030 (5 years, no shortfall) and 2035 (10 years) would pass each time."""
    d, n = _project(tmp_path, "eh_datacenter")
    def stage(period, years, h, lo, hi):
        return {"period": period, "years": years, "lole_h_per_year": h, "lole_ci_h_per_year": [lo, hi]}
    study = _study(late[0] * 10 / 15, [late[1] * 10, late[2] * 10])
    payload = study["report"]["sections"]["certification"]["payload"]
    payload.update(horizon_years=15.0, verdict=verdict if verdict != "warn" else "inconclusive",
                   stages=[stage("2030", 5.0, 0.0, 0.0, 0.0), stage("2035", 10.0, *late)])
    payload["worst_stage"] = payload["stages"][1]
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert row["verdict"] == verdict
    assert row["project_value"]["lole_h_per_year"] == late[0] and row["project_value"]["period"] == "2035"
    assert row["note"].startswith(
        "This is the 2035 period, the worst of 2. The goal has to be met in every period. "
    )


@pytest.mark.parametrize("early, late, shown, verdict", [
    # 2030 has fewer hours, but its feeder bound (3 h/yr) takes its upper end past the goal of 3 h/yr
    ((2.0, 1.9, 2.1, 3.0), (2.5, 2.4, 2.6, None), "2030", "warn"),
    # 2030 fails with fewer hours than the undecided 2035
    ((3.2, 3.1, 3.3, None), (3.4, 1.0, 6.0, None), "2030", "fail"),
    # both pass: the one with the most hours a year
    ((1.0, 0.9, 1.1, None), (2.0, 1.9, 2.1, None), "2035", "pass"),
])
def test_lole_row_never_shows_a_better_period_than_the_worst(tmp_path, early, late, shown, verdict):
    d, n = _project(tmp_path, "eh_datacenter")
    stages = [{"period": p, "years": y, "lole_h_per_year": h, "lole_ci_h_per_year": [lo, hi],
               "critical_pocket_bound_h_per_year": bound}
              for p, y, (h, lo, hi, bound) in (("2030", 5.0, early), ("2035", 10.0, late))]
    study = _study(2.0, [28.0, 32.0], target=3.0)
    payload = study["report"]["sections"]["certification"]["payload"]
    payload.update(horizon_years=15.0, stages=stages, worst_stage=stages[1],
                   verdict={"warn": "inconclusive"}.get(verdict, verdict))
    row = _rows(G.grid_readiness(d, n, PROFILE, eh_study=study, study_edited=False))["lole"]
    assert (row["project_value"]["period"], row["verdict"]) == (shown, verdict)


ODD = [None, True, 0, -1, 10**400, float("nan"), float("inf"), "", "x" * 400, "1", [], [None], [1, 2, 3], {}, {"a": 1}]
#: The values above that a field may hold.
FINE = {
    ("period", "1"),
    ("lole_h_per_year", "0"),
    ("critical_pocket_bound_h_per_year", "0"),
    ("critical_pocket_bound_h_per_year", "None"),
    ("verdict", "None"),
}


def _odd_stages():
    """``(stages, worst_stage)`` of a stored study with one odd value each."""
    good = {"period": "2030", "years": 5.0, "lole_h_per_year": 0.0, "lole_ci_h_per_year": [0.0, 0.0], "verdict": "pass"}
    later = {**good, "period": "2035"}
    for v in ODD:
        yield v, good
        yield [good, v], good
        yield [good, later], v
        yield [good, later], {**good, "period": v}
        for i in (0, 1):
            ci = [0.0, 0.0]
            ci[i] = v
            if (repr(v) != "0") and not (v == -1 and i == 0):
                yield [good, {**later, "lole_ci_h_per_year": ci}], good
        for key in (*good, "critical_pocket_bound_h_per_year"):
            if (key, str(v)) not in FINE:
                yield [good, {**later, key: v}], good
    for key in ("period", "years", "lole_h_per_year", "lole_ci_h_per_year"):
        yield [good, {k: x for k, x in later.items() if k != key}], good
    yield [good, good], good
    yield [good, later], {**good, "period": "2050"}


def test_a_damaged_period_of_an_imported_study_is_unknown_for_every_reader(tmp_path):
    """Security (15): the record travels with an exported project. No reader raises, and none passes the periods left."""
    from services.adequacy.eh_review import review_report
    from services.adequacy.lole_verdict import STAGES_UNREADABLE
    from services.adequacy.verdict_line import verdict_line
    from services.reports.evidence import _t_certification

    d, n = _project(tmp_path, "eh_datacenter")
    study = _study(0.0, [0.0, 0.0], target=3.0)
    payload = study["report"]["sections"]["certification"]["payload"]
    payload.update(horizon_years=15.0, verdict="pass", mc_lole_h=0.0)
    study["report"].update(certified=True, mc_lole_h=0.0)
    inp = G._Inputs(d, n, None, None, study, False)
    count = 0
    for stages, worst in _odd_stages():
        if stages is None and worst is None:
            continue
        payload.update(stages=stages, worst_stage=worst)
        case = f"{str(stages)[:200]} / {str(worst)[:80]}"
        row = G._lole_row(inp)
        assert (row["verdict"], row["note"]) == ("unknown", STAGES_UNREADABLE), case
        rows = dict(_t_certification(payload).rows)
        assert rows["Periods"] == STAGES_UNREADABLE and "pass" not in rows["Verdict"], case
        out = review_report(study["report"])
        assert out["summary"]["verdict"] is None and out["summary"]["certified"] is False, case
        assert out["summary"]["mc_lole_h_per_year"] is None and "worst_stage" not in out["summary"], case
        assert [f["title"] for f in out["findings"] if f["id"].startswith("certification")] == [STAGES_UNREADABLE], case
        assert verdict_line(out["summary"]) == "The study could not certify reliability", case
        count += 1
    assert count > 100


@pytest.mark.parametrize("ci", ODD)
@pytest.mark.parametrize("years", [15.0, *ODD])
def test_the_report_s_interval_reads_any_stored_value(ci, years):
    from services.reports.evidence import _t_certification

    _t_certification({"lole_ci": ci, "horizon_years": years})
    _t_certification({"lole_ci": [0.0, ci], "horizon_years": years})
