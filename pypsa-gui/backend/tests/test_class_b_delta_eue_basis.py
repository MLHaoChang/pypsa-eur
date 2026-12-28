"""
C#14: a class-B row's ΔEUE is the EXPECTED unserved energy per year.

The contingency sweep holds each outage for the whole horizon, so its raw
ΔEUE is "out for the whole horizon". A row showed that figure beside an
occurrence below one per year: a whole year lost per outage. The row now
carries the expected value per year, q × ΔEUE_full ÷ horizon_years (which
is frequency × repair time × lost MW), and keeps the held figure, scaled to
a year, as ``full_outage_eue_mwh``. The money columns do not move.
"""

from __future__ import annotations

import pathlib
import queue
import sys
import threading

import pandas as pd
import pypsa
import pytest

from services.adequacy import sweep as S
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig

# A three-year horizon: two snapshots of 13 140 h each. Distinct, non-unit
# q, MTTR and lost MW, so a dropped ÷years, a doubled q or a swapped factor
# changes the literals below (GK A (47) ruling 6).
YEARS = 3.0
WEIGHT = 8760.0 * YEARS / 2
LOAD_MW = 7.0
Q, MTTR = 0.03, 48.0
VOLL = 3000.0
FULL_HORIZON_MWH = LOAD_MW * 2 * WEIGHT  # 183 960, the sweep's raw hold
FULL_PER_YEAR_MWH = 61_320.0  # 7 MW × 8760 h
EXPECTED_PER_YEAR_MWH = 1_839.6  # 0.03 × 183 960 ÷ 3
OCCURRENCE = 5.475  # 8760 × 0.03 ÷ 48
CRITICALITY = 5_518_800.0  # master: q × ΔEUE_full × VoLL ÷ 3
SEVERITY = CRITICALITY / OCCURRENCE  # 1 008 000 € per outage


def _three_year_network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.snapshot_weightings.loc[:, :] = WEIGHT
    n.add("Carrier", "gas")
    n.add("Bus", "bus_gen", carrier="AC")
    n.add("Bus", "bus_load", carrier="AC")
    n.add("Load", "l", bus="bus_load", p_set=LOAD_MW)
    n.add(
        "Generator", "g", bus="bus_gen", carrier="gas", p_nom=20.0, marginal_cost=10.0
    )
    n.add(
        "Link",
        "tie",
        bus0="bus_gen",
        bus1="bus_load",
        p_nom=20.0,
        efficiency=1.0,
        outage_rate_value=Q,
        outage_rate_basis="FOR",
        mttr_hours=MTTR,
    )
    return n


@pytest.fixture
def three_year_row():
    n = _three_year_network()
    PyPSAService.set_network(n)
    rows, _restore = S.run_class_b_sweep(
        n,
        PyPSAService.get_lock(),
        SolverConfig(voll=VOLL),
        log_queue=queue.SimpleQueue(),
    )
    assert len(rows) == 1
    return rows[0]


def test_delta_eue_is_the_expected_energy_per_year(three_year_row):
    r = three_year_row
    assert r["delta_eue_mwh"] == pytest.approx(EXPECTED_PER_YEAR_MWH, rel=1e-6)
    # The same figure read as frequency × repair time × lost MW.
    assert r["delta_eue_mwh"] == pytest.approx(OCCURRENCE * MTTR * LOAD_MW, rel=1e-6)
    assert r["full_outage_eue_mwh"] == pytest.approx(FULL_PER_YEAR_MWH, rel=1e-6)
    fm = r["failure_mode"]
    assert fm["delta_eue_basis"] == "expected_per_year"
    assert fm["full_outage_eue_mwh"] == pytest.approx(FULL_PER_YEAR_MWH, rel=1e-6)


def test_the_money_is_master_s(three_year_row):
    """F14-1: only ΔEUE moves; criticality and severity are master's."""
    fm = three_year_row["failure_mode"]
    assert fm["occurrence_per_year"] == pytest.approx(OCCURRENCE, rel=1e-9)
    assert fm["criticality_eur_per_year"] == pytest.approx(CRITICALITY, rel=1e-6)
    assert fm["severity_eur"] == pytest.approx(SEVERITY, rel=1e-6)
    assert fm["horizon_years"] == pytest.approx(YEARS)
    # Criticality now follows the row's own ΔEUE.
    assert fm["criticality_eur_per_year"] == pytest.approx(
        three_year_row["delta_eue_mwh"] * VOLL, rel=1e-9
    )


# ── the template ────────────────────────────────────────────────────────────

BACKEND = pathlib.Path(__file__).resolve().parents[1]
TPL_DIR = BACKEND / "project_templates"


@pytest.fixture
def dc_class_b(reset_backend, monkeypatch):
    """The eh_datacenter template solved with its own settings, then swept."""
    sys.path.insert(0, str(TPL_DIR))
    import eh_templates as T
    import routers.simulation as sim_router
    from routers.projects import _solver_config_from_dict
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config
    from services.solver import island as I
    from services.solver_service import run_simulation
    from tests.conftest import install_network_into_backend

    tid = "eh_datacenter"
    isl = load_island_config(TPL_DIR / tid / SIDECAR_NAME)
    isl["cuts"] = []
    monkeypatch.setattr(I, "load_project_island", lambda: isl)
    install_network_into_backend(T.BUILDERS[tid]())
    cfg = _solver_config_from_dict(T.solver_config(tid))
    sim_router._state["solver_config"] = cfg
    n = PyPSAService.get_network()
    status, cond = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **k: None,
    )
    assert status in ("ok", "optimal"), (status, cond)
    rows, _restore = S.run_class_b_sweep(n, PyPSAService.get_lock(), cfg)
    return n, cfg, rows


def test_every_template_row_is_bounded_by_the_year_s_energy_at_risk(dc_class_b):
    from services import period_utils as pu
    from services.adequacy.metrics import horizon_years

    n, cfg, rows = dc_class_b
    w = pu.snapshot_weights(n, "generators")
    p = n.loads_t.p_set.reindex(columns=n.loads.index)
    for name in n.loads.index:
        if name not in n.loads_t.p_set:
            p[name] = n.loads.at[name, "p_set"]
    site_mwh_per_year = float(p.fillna(0.0).sum(axis=1).mul(w).sum()) / horizon_years(n)
    priced = [r for r in rows if r["failure_mode"]]
    assert {r["failure_mode"]["name"] for r in priced} >= {"site_transformer"}
    for r in priced:
        fm = r["failure_mode"]
        # Out for the whole year is at most the site's energy for the year;
        # the expected loss is that times the unavailability.
        assert r["full_outage_eue_mwh"] <= site_mwh_per_year * (1 + 1e-9)
        assert r["delta_eue_mwh"] == pytest.approx(
            r["meta"]["q"] * r["full_outage_eue_mwh"], rel=1e-9
        )
        assert r["delta_eue_mwh"] <= r["full_outage_eue_mwh"]
        assert fm["delta_eue_basis"] == "expected_per_year"
        if fm["in_metric_scope"]:
            assert fm["criticality_eur_per_year"] == pytest.approx(
                r["delta_eue_mwh"] * cfg.voll, rel=1e-9
            )
    tx = next(r for r in priced if r["failure_mode"]["name"] == "site_transformer")
    # One feed to the IT bus: an outage loses the IT load for its repair
    # time, so the expected loss per year is frequency × MTTR × IT load.
    it = float(p["it_load"].mul(w).sum()) / float(w.sum())
    fm = tx["failure_mode"]
    assert tx["delta_eue_mwh"] == pytest.approx(
        fm["occurrence_per_year"] * tx["meta"]["mttr_hours"] * it, rel=1e-3
    )
    assert tx["delta_eue_mwh"] < 0.01 * site_mwh_per_year


# ── class A says its basis too (F14-5) ──────────────────────────────────────


def test_class_a_rows_say_their_delta_eue_basis():
    from services.adequacy.copt import CoptUnit, attribute_criticality, build_copt

    def basis(hours: float) -> str:
        units = [
            CoptUnit(name="g1", capacity_mw=10.0, q=0.05, mttr_hours=50.0),
            CoptUnit(name="g2", capacity_mw=10.0, q=0.05, mttr_hours=50.0),
        ]
        idx = pd.RangeIndex(2)
        rows = attribute_criticality(
            units,
            build_copt(units, delta_mw=1.0),
            pd.Series([15.0, 15.0], index=idx),
            weights=pd.Series([hours / 2] * 2, index=idx),
            voll=VOLL,
        )
        (b,) = {r["failure_mode"]["delta_eue_basis"] for r in rows}
        return b

    assert basis(8760.0) == "expected_per_year"
    assert basis(8760.0 * YEARS) == "expected_per_horizon"


# ── rows saved before C#14 (F14-4) ──────────────────────────────────────────

# A class-B row as master wrote it: no delta_eue_basis, the full-horizon hold.
MASTER_B = {
    "mode_id": "link:tx:forced_outage",
    "name": "tx",
    "failure_class": "B",
    "component_class": "Link",
    "occurrence_per_year": 0.6,
    "occurrence_basis": "FOR",
    "severity_eur": 1.0e6,
    "criticality_eur_per_year": 6.0e5,
    "criticality_basis": "annualised",
    "horizon_years": 1.0,
    "in_metric_scope": True,
    "engine": "lp_proxy",
    "fidelity": "deterministic_scenario",
    "delta_eue_mwh": 8760.0,
}
MASTER_A = {
    "mode_id": "generator:g:forced_outage",
    "name": "g",
    "failure_class": "A",
    "component_class": "Generator",
    "occurrence_per_year": 2.0,
    "occurrence_basis": "FOR",
    "severity_eur": 10.0,
    "criticality_eur_per_year": 20.0,
    "criticality_basis": "annualised",
    "horizon_years": 1.0,
    "in_metric_scope": True,
    "engine": "copt",
    "fidelity": "analytic_convolution",
    "delta_eue_mwh": 0.5,
}


def test_a_saved_fmea_top_never_shows_the_old_class_b_figure_as_expected():
    from services.adequacy.eh_report import mark_legacy_fmea_top
    from services.adequacy.worksheet import LEGACY_DELTA_EUE_NOTE

    saved = {
        "rows": [dict(MASTER_B)],
        "class_a": {"rows": [dict(MASTER_A)], "copt_fidelity_note": None},
    }
    out = mark_legacy_fmea_top(saved)
    (b,) = out["rows"]
    assert b["delta_eue_mwh"] is None
    assert b["full_horizon_eue_mwh_legacy"] == 8760.0
    assert b["delta_eue_basis"] == "full_horizon_legacy"
    assert out["delta_eue_caveat"] == LEGACY_DELTA_EUE_NOTE
    # The money was already per year: no criticality caveat, A untouched.
    assert "criticality_caveat" not in out
    assert out["class_a"]["rows"] == [MASTER_A]
    assert out["class_a"]["copt_fidelity_note"] is None
    assert out["class_a"]["delta_eue_caveat"] == LEGACY_DELTA_EUE_NOTE
    assert saved["rows"][0]["delta_eue_mwh"] == 8760.0  # not mutated
    # A current payload comes back as it is.
    current = {
        "rows": [
            {**MASTER_B, "delta_eue_mwh": 43.8, "delta_eue_basis": "expected_per_year"}
        ]
    }
    assert mark_legacy_fmea_top(current) is current


def test_a_saved_sweep_record_s_class_b_figure_is_blanked_on_the_live_path(monkeypatch):
    from contextlib import nullcontext

    from services.adequacy import copt_endpoint as ce

    monkeypatch.setattr(ce, "build_copt_payload", lambda *a, **k: None)
    fm = {k: v for k, v in MASTER_B.items() if k != "delta_eue_mwh"}
    record = {
        "status": "done",
        "rows": [
            {
                "id": fm["mode_id"],
                "status": "ok",
                "delta_eue_mwh": 8760.0,
                "failure_mode": fm,
            }
        ],
    }
    p = ce.build_fmea_modes_payload(
        None, SolverConfig(voll=VOLL), sweep_record=record, get_lock=nullcontext
    )
    (m,) = p["per_mode"]
    assert m["delta_eue_mwh"] is None
    assert m["delta_eue_basis"] == "full_horizon_legacy"
    assert m["criticality_eur_per_year"] == MASTER_B["criticality_eur_per_year"]


def test_the_workbook_says_each_delta_eue_basis_and_never_mixes_a_highest():
    from services.results_workbook import views_adequacy as V

    new_b = {
        **MASTER_B,
        "delta_eue_mwh": 43.8,
        "delta_eue_basis": "expected_per_year",
        "full_outage_eue_mwh": 8760.0,
    }
    stress = {
        **MASTER_B,
        "failure_class": "C",
        "criticality_basis": "per_event",
        "delta_eue_mwh": 99.0,
    }
    assert V._fmea_row(new_b)["ΔEUE basis"] == "expected, per year"
    assert V._fmea_row(new_b)[V.FULL_OUTAGE_EUE] == 8760.0
    assert V._fmea_row(stress)["ΔEUE basis"] == "per event, the scenario held"
    assert V._delta_basis(MASTER_B) == "full_horizon_legacy"
    assert V._delta_basis(MASTER_A) == "expected_per_horizon"


def test_the_study_route_marks_a_saved_report_as_the_report_route_does(client):
    """The panel reads ``GET /results/eh_study``'s report first, so an old
    record there is marked too (the screenshot pass found it unmarked)."""
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_active_context()
    ctx.adoptable = True  # for the session under test
    ctx.solver_state["eh_study"] = {
        "status": "done",
        "report": {
            "sections": {
                "fmea_top": {
                    "status": "ok",
                    "payload": {
                        "rows": [dict(MASTER_B)],
                        "class_a": {
                            "rows": [dict(MASTER_A)],
                            "copt_fidelity_note": None,
                        },
                    },
                }
            }
        },
    }
    body = client.get("/api/results/eh_study").json()
    payload = body["report"]["sections"]["fmea_top"]["payload"]
    (b,) = payload["rows"]
    assert b["delta_eue_mwh"] is None
    assert b["delta_eue_basis"] == "full_horizon_legacy"
    assert payload["class_a"]["delta_eue_caveat"].startswith("Saved before")


def test_the_highest_delta_eue_is_one_basis_or_none():
    from services.results_workbook import views_adequacy as V

    one = V._highest_delta([43.8, 12.0], {"expected_per_year"})
    assert one.unit == "MWh (expected, per year)"
    assert list(one.by.values()) == [43.8]
    mixed = V._highest_delta([43.8, 99.0], {"expected_per_year", "per_event"})
    assert mixed.unit == "MWh (rows on different bases)"
    assert list(mixed.by.values()) == [None]
    blank = V._highest_delta([43.8, None], {"expected_per_year"})
    assert list(blank.by.values()) == [None]
    assert list(V._highest_delta([], {"expected_per_year"}).by.values()) == [None]


def test_only_a_class_b_row_with_a_delta_and_no_basis_is_legacy():
    from services.adequacy.worksheet import (
        is_legacy_class_b_delta,
        mark_legacy_delta_eue,
    )

    assert is_legacy_class_b_delta(MASTER_B)
    # An unsolved contingency carries no ΔEUE: nothing to blank.
    assert not is_legacy_class_b_delta({**MASTER_B, "delta_eue_mwh": None})
    assert not is_legacy_class_b_delta(MASTER_A)
    assert not is_legacy_class_b_delta(
        {**MASTER_B, "delta_eue_basis": "expected_per_year"}
    )
    assert mark_legacy_delta_eue("not a row") == "not a row"


def test_a_payload_old_only_in_its_criticality_gets_that_caveat_alone():
    from services.adequacy.eh_report import (
        LEGACY_CRITICALITY_NOTE,
        mark_legacy_fmea_top,
    )

    old_a = {k: v for k, v in MASTER_A.items() if k != "criticality_basis"}
    new_b = {**MASTER_B, "delta_eue_basis": "expected_per_year"}
    out = mark_legacy_fmea_top({"rows": [new_b], "class_a": {"rows": [old_a]}})
    assert out["criticality_caveat"] == LEGACY_CRITICALITY_NOTE
    assert "delta_eue_caveat" not in out
    assert "delta_eue_caveat" not in out["class_a"]
    assert out["class_a"]["rows"][0]["criticality_basis"] == "per_horizon_legacy"
    assert out["rows"] == [new_b]


def test_the_report_caption_says_why_an_old_class_b_delta_eue_is_blank():
    from services.adequacy.worksheet import LEGACY_DELTA_EUE_NOTE
    from services.reports.evidence import _legacy_caveat

    assert _legacy_caveat({"rows": [dict(MASTER_B)]}) == f"{LEGACY_DELTA_EUE_NOTE} "
    assert _legacy_caveat({"rows": [{**MASTER_B, "delta_eue_basis": "x"}]}) == ""


def test_criticality_is_master_s_to_the_last_bit(monkeypatch):
    """GK A (50), F14-1: q × held × VoLL × scale in master's order, so no
    last-bit drift flips a criticality tie. Master gives this literal on this
    input; q × (held × scale) × VoLL differs in the last bit."""
    cid = "link:tie:forced_outage"
    meta = {
        "name": "tie",
        "q": 0.03,
        "mttr_hours": 48.0,
        "basis": "FOR",
        "in_metric_scope": True,
    }
    monkeypatch.setattr(S, "class_b_scan", lambda n: ([{"id": cid, "meta": meta}], []))
    monkeypatch.setattr(
        S,
        "run_contingency_sweep",
        lambda *a, **k: {
            "contingencies": {cid: {"status": "ok", "delta_eue_mwh": 123456.789}},
            "base_restored": True,
        },
    )
    monkeypatch.setattr(S, "_process_loss_rows", lambda *a, **k: None)
    rows, _ = S.run_class_b_sweep(
        _three_year_network(), None, SolverConfig(voll=8123.4)
    )
    (r,) = rows
    assert r["failure_mode"]["criticality_eur_per_year"] == 10028888.797625998
    assert r["delta_eue_mwh"] == pytest.approx(0.03 * 123456.789 / 3, rel=1e-12)
