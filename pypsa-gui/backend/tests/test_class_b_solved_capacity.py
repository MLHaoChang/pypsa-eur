# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Coherence issue 15: the class-B link sweep reads the solved size.

``class_b_scan`` read ``p_nom``, so a link the solver sized from 0 dropped out
of the sweep and out of every list. It now reads ``copt.solved_capacity`` under
the activity mask, and names each link with outage data that it leaves out.
"""

from __future__ import annotations

import copy
import json
import pathlib
import queue
import types

import pandas as pd
import pypsa
import pytest

from services import study_state
from services.adequacy import sweep as S
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig

LOAD_MW = 50.0
OUTAGE = {"outage_rate_value": 0.02, "outage_rate_basis": "FOR", "mttr_hours": 24.0}


def _net(periods=None) -> pypsa.Network:
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=2, freq="h")
    if periods:
        n.set_snapshots(pd.MultiIndex.from_product([periods, hours]))
        n.investment_periods = periods
    else:
        n.set_snapshots(hours)
    n.add("Carrier", "gas")
    for b in ("bus_gen", "bus_load"):
        n.add("Bus", b, carrier="AC")
    n.add("Load", "l", bus="bus_load", p_set=LOAD_MW)
    n.add(
        "Generator", "g", bus="bus_gen", carrier="gas", p_nom=200.0, marginal_cost=10.0
    )
    return n


def _link(n, name, **kw):
    n.add(
        "Link",
        name,
        bus0="bus_gen",
        bus1="bus_load",
        **{"p_nom": 100.0, **OUTAGE, **kw},
    )


def _sized(n, name, p_nom_opt, **kw):
    """An extendable link as a solve leaves it: ``p_nom`` 0, ``p_nom_opt`` set."""
    _link(
        n,
        name,
        p_nom=0.0,
        p_nom_extendable=True,
        p_nom_max=200.0,
        capital_cost=1.0,
        **kw,
    )
    n.links.at[name, "p_nom_opt"] = p_nom_opt


def _swept(n):
    return [c["meta"]["name"] for c in S.class_b_contingencies(n)]


def _left_out(n):
    return {e["name"]: e["reason"] for e in S.class_b_left_out(n)}


def test_a_link_the_solver_sized_is_swept_and_its_outage_priced():
    n = _net()
    _link(n, "tie", p_nom=0.0, p_nom_extendable=True, p_nom_max=200.0, capital_cost=1.0)
    status = n.optimize(solver_name="highs", include_objective_constant=False)
    assert status == ("ok", "optimal")
    assert n.links.at["tie", "p_nom"] == 0.0
    assert n.links.at["tie", "p_nom_opt"] == pytest.approx(LOAD_MW)

    assert _swept(n) == ["tie"]
    PyPSAService.set_network(n)
    rows, restore = S.run_class_b_sweep(
        n,
        PyPSAService.get_lock(),
        SolverConfig(voll=3000.0),
        log_queue=queue.SimpleQueue(),
    )
    assert [r["meta"]["name"] for r in rows] == ["tie"]
    # The whole load strands for the whole year.
    assert rows[0]["full_outage_eue_mwh"] == pytest.approx(LOAD_MW * 8760.0, rel=1e-3)
    assert "left_out" not in restore


def test_a_declined_link_is_not_swept_and_is_named():
    n = _net()
    _link(n, "tie")
    _sized(n, "declined", 0.0)
    assert _swept(n) == ["tie"]
    assert _left_out(n) == {"declined": S.LEFT_OUT_NOT_BUILT}


def test_an_inactive_link_is_not_swept_and_is_named():
    n = _net()
    _link(n, "tie")
    _link(n, "off", active=False)
    assert _swept(n) == ["tie"]
    assert _left_out(n) == {"off": "not active in any period"}


def test_a_link_is_swept_when_any_period_has_it():
    n = _net(periods=[2030, 2040])
    _link(n, "late", build_year=2040, lifetime=30.0)
    _link(n, "gone", build_year=2000, lifetime=20.0)
    assert _swept(n) == ["late"]
    assert _left_out(n) == {"gone": "not active in any period"}


def test_a_link_without_outage_data_is_not_listed():
    n = _net()
    n.add("Link", "silent", bus0="bus_gen", bus1="bus_load", p_nom=0.0)
    assert _swept(n) == [] and _left_out(n) == {}


def test_the_sweep_names_the_left_out_link_when_nothing_is_swept():
    n = _net()
    _link(n, "off", active=False)
    rows, restore = S.run_class_b_sweep(n, None, SolverConfig(voll=3000.0))
    assert rows == []
    assert restore["left_out"] == [
        {"name": "off", "reason": "not active in any period"}
    ]


# ── the tolerance and the order of the three rules ───────────────────────


@pytest.mark.parametrize(
    ("size", "swept"),
    [
        (0.0, False),
        (1e-9, False),
        (1e-6, False),
        (1e-5, False),
        (1.1e-5, True),
        (0.01, True),
    ],
)
def test_solver_noise_is_not_capacity(size, swept):
    n = _net()
    _sized(n, "sized", size)
    _link(n, "fixed", p_nom=size)
    assert _swept(n) == (["sized", "fixed"] if swept else [])
    assert _left_out(n) == (
        {}
        if swept
        else {"sized": S.LEFT_OUT_NOT_BUILT, "fixed": S.LEFT_OUT_NO_CAPACITY}
    )


def test_a_left_out_link_is_not_also_on_the_refused_list():
    n = _net()
    _link(n, "off", active=False, p_nom=0.0, outage_rate_basis="EAF")
    _sized(n, "declined", 0.0, outage_rate_basis="EAF")
    _link(n, "refused", outage_rate_basis="EAF")
    out, refused = S.class_b_scan(n)
    assert out == [] and [e["name"] for e in refused] == ["refused"]
    assert _left_out(n) == {
        "off": S.LEFT_OUT_INACTIVE,
        "declined": S.LEFT_OUT_NOT_BUILT,
    }


def test_the_text_names_five_links_and_counts_the_rest():
    entries = [{"name": f"l{i}", "reason": "r"} for i in range(7)]
    five = "not evaluated: " + "; ".join(f"l{i} (r)" for i in range(5))
    assert S.left_out_text(entries[:5]) == five
    assert S.left_out_text(entries) == five + "; and 2 more"


# ── save and reopen ──────────────────────────────────────────────────────


def test_the_reasons_and_the_sizes_survive_save_and_reopen(
    client, install_network, session_ctx, registry_key_for
):
    from tests.test_eh_study_record_survives_reactivation import _drop_resident

    n = _net()
    _sized(n, "built", 49.7)
    _sized(n, "declined", 0.0)
    _link(n, "empty", p_nom=0.0)
    _link(n, "off", active=False)
    install_network(n)
    r = client.post("/api/projects/class-b", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    _drop_resident(registry_key_for, "class-b")
    assert client.post("/api/projects/class-b/activate").status_code == 200

    reopened = session_ctx(client).network
    assert reopened is not n
    assert _swept(reopened) == ["built"]
    assert _left_out(reopened) == {
        "declined": "no capacity in this plan: the solve built none, or it has not been solved",
        "empty": "no capacity entered",
        "off": "not active in any period",
    }


# ── a sized grid import that is also the commercial connection ───────────


def test_the_outage_of_a_sized_poc_link_solves(reset_backend):
    n = _net()
    n.add(
        "Generator",
        "backup",
        bus="bus_load",
        carrier="gas",
        p_nom=20.0,
        marginal_cost=500.0,
    )
    _link(
        n, "grid", p_nom=0.0, p_nom_extendable=True, p_nom_max=200.0, capital_cost=1.0
    )
    assert (
        n.optimize(solver_name="highs", include_objective_constant=False)[1]
        == "optimal"
    )
    assert n.links.at["grid", "p_nom_opt"] == pytest.approx(LOAD_MW)
    tariff = {
        "id": "t",
        "name": "t",
        "jurisdiction": "DE",
        "valid_from": "2029-01-01",
        "items": [
            {
                "id": "energy",
                "kind": "energy",
                "unit": "per_kwh",
                "periods": [{"name": "all", "rate": 0.01}],
            }
        ],
    }
    PyPSAService.set_network(n)
    cfg = SolverConfig(
        voll=3000.0, commercial={"poc_link": "grid", "import_tariff": tariff}
    )
    rows, _restore = S.run_class_b_sweep(
        n, PyPSAService.get_lock(), cfg, log_queue=queue.SimpleQueue()
    )
    assert [(r["meta"]["name"], r["status"]) for r in rows] == [("grid", "ok")]
    # 50 MW of load, 20 MW of it on the backup.
    assert rows[0]["full_outage_eue_mwh"] == pytest.approx(30.0 * 8760.0, rel=1e-3)
    assert rows[0]["failure_mode"]["criticality_eur_per_year"] > 0


# ── left_out on every surface ────────────────────────────────────────────

OFF = [{"name": "off", "reason": S.LEFT_OUT_INACTIVE}]


@pytest.fixture
def held(monkeypatch):
    """The contingency solves replaced by one fixed held figure."""

    def fake(network, lock, cfg, contingencies, **_kw):
        return {
            "contingencies": {
                c["id"]: {"status": "optimal", "delta_eue_mwh": 7.0}
                for c in contingencies
            },
            "base_restored": None,
            "base_restore_status": None,
            "aborted": False,
        }

    monkeypatch.setattr(S, "run_contingency_sweep", fake)


def _surface_net(*, tie=True, off=True):
    n = _net()
    if tie:
        _link(n, "tie")
    if off:
        _link(n, "off", active=False)
    return n


def _sweep_record(n):
    import routers.results as R
    from routers.simulation import _state

    PyPSAService.set_network(n)
    _state.pop("fmea_sweep", None)
    _state["solver_config"] = SolverConfig(voll=3000.0)
    _state["status"] = "idle"
    try:
        assert R.post_fmea_sweep(body=R.FmeaSweepRequest())["status"] == "running"
        _state["fmea_sweep"]["thread"].join(timeout=60)
        return R.get_fmea_sweep()
    finally:
        _state.pop("fmea_sweep", None)


def test_the_sweep_record_and_its_worksheet_name_the_link(held):
    import threading

    from services.adequacy.copt_endpoint import _live_fmea_modes

    record = _sweep_record(_surface_net())
    assert record["status"] == "done" and record["left_out"] == OFF
    assert record[S.CLASS_B_RULE_KEY] == S.CLASS_B_RULE
    out = _live_fmea_modes(
        _surface_net(), SolverConfig(voll=3000.0), record, lambda: threading.RLock()
    )
    assert out["sweep_left_out"] == OFF and "sweep_basis_refused" not in out
    assert "left_out" not in _sweep_record(_surface_net(off=False))


def _fmea_top(n, monkeypatch):
    from services.adequacy import eh_study as E
    from tests.test_lg13c_refused_basis_readers import _FakeStudy

    monkeypatch.setattr(E, "_class_a_block", lambda *_a: {})
    monkeypatch.setattr(E, "_closed_import_links", lambda *_a: [])
    st = _FakeStudy(n)
    E._stage_fmea_top(st)
    return st.sections["fmea_top"]


def test_the_study_section_and_its_worksheet_name_the_link(held, monkeypatch):
    from services.adequacy.copt_endpoint import _study_fmea_modes

    status, payload, note = _fmea_top(_surface_net(), monkeypatch)
    assert status == "ok" and payload["left_out"] == OFF
    assert "not evaluated: off (not active in any period)" in note
    assert _study_fmea_modes(payload, 2.0, None)["study_left_out"] == OFF

    status, payload, note = _fmea_top(_surface_net(tie=False), monkeypatch)
    assert status == "not_established" and payload["left_out"] == OFF
    assert note.endswith(
        "no Class-B Link evaluated; not evaluated: off (not active in any period)"
    )
    _status, payload, note = _fmea_top(_surface_net(off=False), monkeypatch)
    assert "left_out" not in payload and "not evaluated" not in note


def test_a_study_sweep_that_does_not_run_still_names_the_link(held, monkeypatch):
    from tests.test_lg13c_refused_basis_readers import _FakeStudy

    monkeypatch.setattr(_FakeStudy, "remaining", lambda _self: 1)
    status, payload, note = _fmea_top(_surface_net(), monkeypatch)
    assert status == "not_established" and "not run: the sweep needs 2" in note
    assert payload["left_out"] == OFF
    monkeypatch.undo()

    many = _surface_net()
    for i in range(S.MAX_CLASS_B_LINKS):
        _link(many, f"l{i}")
    status, payload, note = _fmea_top(many, monkeypatch)
    assert status == "not_established" and "exceed the class-B budget" in note
    assert payload["left_out"] == OFF

    monkeypatch.setattr(
        S,
        "run_class_b_sweep",
        lambda *_a, **_k: ([], {"aborted": True, "left_out": OFF}),
    )
    status, payload, note = _fmea_top(_surface_net(), monkeypatch)
    assert status == "not_established" and "aborted mid-sweep" in note
    assert payload["left_out"] == OFF


# ── readiness ────────────────────────────────────────────────────────────


def _ready(n, budget=50):
    from models.energy_hub import default_strong_grid_pack
    from services.adequacy.eh_readiness import eh_readiness

    out = eh_readiness(
        n,
        default_strong_grid_pack(),
        budget_solves=budget,
        stages=["apply_pack", "ens_solve", "fmea_top"],
        voll=3000.0,
    )
    return next(r for r in out["stages"] if r["stage"] == "fmea_top")


def test_readiness_counts_a_link_not_sized_yet_as_an_upper_bound():
    n = _surface_net(off=False)
    row = _ready(n)
    assert (row["prediction"], row["solves"], row["basis"]) == ("run", 2, "exact")
    _sized(n, "unsized", 0.0)
    row = _ready(n)
    assert (row["prediction"], row["solves"], row["basis"]) == ("run", 3, "upper_bound")
    # ens_solve takes one of the three: two are left for at most three.
    row = _ready(n, budget=3)
    assert (row["prediction"], row["solves"]) == ("may_skip_budget", 0)
    assert row["reason"] == "needs 3 solves, 2 left"


def test_readiness_runs_the_links_it_can_beside_one_left_out():
    row = _ready(_surface_net())
    assert (row["prediction"], row["solves"], row["reason"]) == ("run", 2, None)
    row = _ready(_surface_net(tie=False, off=False))
    assert row["reason"] == "no Class-B-eligible Links (no outage data)"


def test_readiness_never_counts_an_unsized_link_the_sweep_refuses():
    n = _net()
    _sized(n, "refused", 0.0, outage_rate_basis="EAF")
    row = _ready(n)
    assert (row["prediction"], row["solves"]) == ("not_established", 0)
    assert "refused (no capacity in this plan" in row["reason"]
    _link(n, "tie")
    assert _ready(n)["basis"] == "exact"


def test_readiness_says_the_sweep_may_not_fit_its_link_budget():
    n = _surface_net(off=False)
    for i in range(S.MAX_CLASS_B_LINKS - 1):
        _sized(n, f"u{i}", 0.0)
    row = _ready(n)
    assert (row["prediction"], row["solves"]) == ("run", S.MAX_CLASS_B_LINKS + 1)
    _sized(n, "one_more", 0.0)
    row = _ready(n)
    assert (row["prediction"], row["solves"]) == ("may_skip_budget", 0)
    assert row["reason"] == (
        "up to 21 links with outage data if the plan builds them all, over the "
        "sweep's budget of 20"
    )


def test_readiness_names_the_links_when_none_can_be_swept():
    row = _ready(_surface_net(tie=False))
    assert row["prediction"] == "not_established"
    assert row["reason"] == (
        "no Class-B Link evaluated; not evaluated: off (not active in any period)"
    )


# ── records written before the rule ──────────────────────────────────────

#: A finished FMEA sweep and Energy Hub study written by master 3ec1ec89 on
#: `_records_net`: both ran on "tie" alone, the 20 MW "grid" was built.
RECORDS = json.loads(
    (
        pathlib.Path(__file__).parent / "fixtures" / "class_b_records_master.json"
    ).read_text()
)


def _records_net(*, grid=True):
    n = _net()
    _link(n, "tie", p_nom=30.0)
    if grid:
        _sized(n, "grid", 20.0)
    return n


def _edited(record, **kw):
    return study_state.edited_since(record, revision=record["network_revision"], **kw)


@pytest.mark.parametrize("study", ["fmea_sweep", "eh_study"])
def test_a_master_record_is_out_of_date_where_the_scan_picks_other_links(study):
    record = RECORDS[study]
    assert record["status"] == "done"
    assert _swept(_records_net()) == ["tie", "grid"]
    assert _edited(record, network=_records_net()) is True
    # The same links on both rules: master's reading, current.
    assert _edited(record, network=_records_net(grid=False)) is False
    switched_off = _records_net(grid=False)
    _link(switched_off, "off", active=False)
    assert _edited(record, network=switched_off) is True
    # A record written by the new rule is judged by the revision alone.
    stamped = {**record, S.CLASS_B_RULE_KEY: S.CLASS_B_RULE}
    assert _edited(stamped, network=_records_net()) is False
    # No network to tell by, or one that cannot be read: unknown.
    assert _edited(record) is None
    broken = types.SimpleNamespace(links=_records_net().links)
    assert _edited(record, network=broken) is None
    assert _edited(record, ctx=types.SimpleNamespace(network=_records_net())) is True


def test_a_master_study_without_a_link_sweep_keeps_its_reading():
    record = copy.deepcopy(RECORDS["eh_study"])
    del record["report"]["sections"]["fmea_top"]
    assert _edited(record, network=_records_net()) is False
    # A section that cannot be read cannot vouch for it.
    for sections in ([1], {"fmea_top": [1]}, {"fmea_top": {"payload": [1]}}):
        record["report"]["sections"] = sections
        assert _edited(record, network=_records_net(grid=False)) is None


def test_a_named_project_is_read_before_the_active_one(reset_backend):
    PyPSAService.set_network(_records_net(grid=False))
    moved = study_state.class_b_rule_moved
    named = types.SimpleNamespace(network=_records_net())
    assert moved(RECORDS["fmea_sweep"]) is False
    assert moved(RECORDS["fmea_sweep"], ctx=named) is True


def test_a_record_of_another_study_keeps_its_reading():
    # Frontier and coupling-loop records: rows, but no link sweep.
    for record in ({"rows": []}, {"base_restore_status": None}):
        record |= {"status": "done", "network_revision": 1}
        assert _edited(record, network=_records_net()) is False


@pytest.mark.parametrize("study", ["fmea_sweep", "eh_study"])
def test_the_readers_show_a_master_record_as_out_of_date(study, reset_backend):
    import routers.results as R
    from routers.simulation import _state
    from services import dirty_state
    from services.adequacy.copt_endpoint import _edited_since_sweep

    for grid, edited in ((True, True), (False, False)):
        PyPSAService.set_network(_records_net(grid=grid))
        record = {**RECORDS[study], "network_revision": dirty_state.revision()}
        if study == "fmea_sweep":
            assert _edited_since_sweep(record) is edited
            continue
        _state[study] = record
        try:
            assert R.get_eh_study()["edited_since_study"] is edited
        finally:
            _state.pop(study, None)
