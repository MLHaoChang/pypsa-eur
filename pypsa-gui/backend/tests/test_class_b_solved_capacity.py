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
from services.adequacy.occurrence import not_checked_text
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
    five = "Left out: “l0”, r · “l1”, r · “l2”, r · “l3”, r · “l4”, r"
    assert S.left_out_text(entries[:5]) == f"{five}."
    assert S.left_out_text(entries[:6]) == f"{five} · and 1 more."
    assert S.left_out_text(entries) == f"{five} · and 2 more."


def test_refused_and_left_out_links_are_a_sentence_each():
    refused = [{"name": "eaf", "basis": "EAF", "reason": "why"}]
    left_out = [{"name": "off", "reason": S.LEFT_OUT_INACTIVE}]
    first = "“eaf” was not checked, because its outage-rate basis is “EAF”. Enter its FOR or EFORd instead."
    second = "Left out: “off”, not active in any period."
    assert S.not_swept_text(refused, left_out) == f"{first} {second}"
    assert S.not_swept_text(refused, []) == first
    assert S.not_swept_text(None, left_out) == second
    assert S.not_swept_text([], None) == ""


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
        "declined": "no capacity in this plan (none built, or not solved yet)",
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


BASIS_CASES = json.loads(
    (
        pathlib.Path(__file__).parent / "fixtures" / "basis_not_checked_sentences.json"
    ).read_text("utf-8")
)


@pytest.mark.parametrize("case", BASIS_CASES, ids=lambda c: c["id"])
def test_the_note_the_readiness_reason_and_the_tab_say_one_sentence(case):
    """The tab's test (`fmea.test.ts`) reads the same cases."""
    from services.adequacy.eh_readiness import _stage_estimate

    refused = case["refused"]
    assert not_checked_text(refused) == case["text"]
    # What the study's note ends with (`_stage_fmea_top`).
    assert S.not_swept_text(refused, []) == case["text"]
    ctx = {
        "voll_ok": True,
        "class_b": {"k": 0, "error": None, "basis_refused": refused},
    }
    why = _stage_estimate("fmea_top", None, None, ctx)[2]
    assert why == f"{S.NO_LINK_RANKED} {case['text']}"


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
    assert note.endswith(". Left out: “off”, not active in any period.")
    assert _study_fmea_modes(payload, 2.0, None)["study_left_out"] == OFF

    status, payload, note = _fmea_top(_surface_net(tie=False), monkeypatch)
    assert status == "not_established" and payload["left_out"] == OFF
    assert note.endswith(
        "No link outage was ranked. Left out: “off”, not active in any period."
    )
    _status, payload, note = _fmea_top(_surface_net(off=False), monkeypatch)
    assert "left_out" not in payload and "Left out" not in note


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
    assert row["reason"] == (
        "No link outage was ranked. Left out: “refused”, no capacity in this "
        "plan (none built, or not solved yet)."
    )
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
        "up to 21 links with outage data if the plan builds them all, and one "
        "sweep takes at most 20"
    )


def test_readiness_names_the_links_when_none_can_be_swept():
    row = _ready(_surface_net(tie=False))
    assert row["prediction"] == "not_established"
    assert row["reason"] == (
        "No link outage was ranked. Left out: “off”, not active in any period."
    )


def test_a_link_named_after_the_budget_does_not_read_as_skipped_for_budget():
    n = _net()
    _link(n, "budget_tie", active=False)
    row = _ready(n)
    assert "“budget_tie”" in row["reason"]
    assert row["prediction"] == "not_established"


def test_too_many_links_reads_as_skipped_for_budget():
    n = _net()
    for i in range(S.MAX_CLASS_B_LINKS + 1):
        _link(n, f"l{i}")
    row = _ready(n)
    assert (row["prediction"], row["solves"]) == ("skipped_budget", 0)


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


def _edited(record, network=None, **kw):
    ctx = None if network is None else types.SimpleNamespace(network=network)
    return study_state.edited_since(
        record, revision=record["network_revision"], ctx=ctx, **kw
    )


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


def test_a_master_sweep_of_scenarios_alone_is_judged_by_the_links_it_missed():
    # Every sweep looks for links; one that found none holds class C rows only.
    record = copy.deepcopy(RECORDS["fmea_sweep"])
    for row in record["rows"]:
        row["failure_mode"]["failure_class"] = "C"
    assert _edited(record, network=_records_net()) is True
    assert _edited(record, network=_records_net(grid=False)) is False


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


RULE = "link_sweep_rule_changed"
#: (a link the new rule adds, an edit since) -> (flag, cause); an edit wins.
CAUSES = [
    pytest.param(True, False, True, RULE, id="rule"),
    pytest.param(False, True, True, None, id="edit"),
    pytest.param(True, True, True, None, id="both"),
    pytest.param(False, False, False, None, id="neither"),
]


@pytest.fixture
def install(reset_backend, monkeypatch):
    """The master record ``study`` in the open project, as the app holds it."""
    from routers.simulation import _state
    from services import dirty_state
    from services.adequacy.eh_report import EH_REPORT_STORE_KEY

    def put(study, grid, edited):
        PyPSAService.set_network(_records_net(grid=grid))
        record = copy.deepcopy(RECORDS[study])
        record["network_revision"] = dirty_state.revision() - edited
        for key in ("fmea_sweep", "eh_study", EH_REPORT_STORE_KEY):
            monkeypatch.delitem(_state, key, raising=False)
        monkeypatch.setitem(_state, study, record)
        if study == "eh_study":
            monkeypatch.setitem(_state, EH_REPORT_STORE_KEY, record["report"])
        monkeypatch.setitem(_state, "solver_config", SolverConfig(voll=3000.0))
        return record

    return put


@pytest.mark.parametrize(("grid", "edit", "flag", "cause"), CAUSES)
def test_every_study_route_sends_the_cause_beside_the_flag(
    install, grid, edit, flag, cause
):
    import routers.results as R

    install("eh_study", grid, edit)
    for read in (R.get_eh_study, R.get_eh_reference_design, R.get_eh_review):
        body = read()
        assert body["edited_since_study"] is flag, read
        assert body.get("edited_since_study_cause") == cause, read
        assert ("edited_since_study_cause" in body) is (cause is not None), read
    modes = R.get_fmea_modes()
    assert modes["source"] == "eh_study" and modes["edited_since_study"] is flag
    assert modes.get("edited_since_study_cause") == cause
    assert "edited_since_sweep_cause" not in modes


@pytest.mark.parametrize(("grid", "edit", "flag", "cause"), CAUSES)
def test_the_sweep_rows_carry_the_cause_beside_the_flag(
    install, grid, edit, flag, cause
):
    import routers.results as R
    from services.adequacy import fmea_sweep_runner as F

    record = install("fmea_sweep", grid, edit)
    modes = R.get_fmea_modes()
    assert modes["source"] == "live" and modes["edited_since_sweep"] is flag
    assert modes.get("edited_since_sweep_cause") == cause
    assert "edited_since_study_cause" not in modes
    state, swept = F._sweep_reference(record)
    assert state == ("rule_changed" if cause else "stale" if flag else "current")
    assert bool(swept) is not flag
    assert F.SWEEP_REFERENCE_WORDS["rule_changed"] == (
        "the link-outage check has changed since the last sweep, so its "
        "figures are not shown"
    )


def test_a_sweep_beside_the_study_rows_keeps_its_own_cause(install):
    import routers.results as R
    from routers.simulation import _state

    install("eh_study", True, False)
    # Older than the study, so the study's rows are the ones served.
    _state["fmea_sweep"] = {
        **copy.deepcopy(RECORDS["fmea_sweep"]),
        "network_revision": _state["eh_study"]["network_revision"],
    }
    try:
        modes = R.get_fmea_modes()
    finally:
        _state.pop("fmea_sweep", None)
    assert modes["source"] == "eh_study"
    assert modes["edited_since_study_cause"] == RULE
    assert modes["edited_since_sweep_cause"] == RULE


@pytest.mark.parametrize(("grid", "edit", "flag", "cause"), CAUSES)
def test_the_workbook_note_names_the_cause(install, grid, edit, flag, cause):
    from routers.simulation import _state
    from services.results_workbook.views_adequacy import _fmea

    install("eh_study", grid, edit)
    view = _fmea(
        types.SimpleNamespace(
            name="Base",
            network=PyPSAService.get_network(),
            cfg=_state["solver_config"],
            context=None,
            solver_state=dict(_state),
        )
    )
    note = next(n for n in view.notes if "Energy Hub study" in n)
    checked = "the link-outage check has changed since that study" in note
    edited = "the network was edited since that study" in note
    assert (checked, edited) == (cause is not None, flag and cause is None)


@pytest.mark.parametrize("study", ["fmea_sweep", "eh_study"])
def test_the_rule_alone_is_the_cause_only_when_nothing_else_moved(install, study):
    record = install(study, True, False)
    assert study_state.edited_since(record) is True
    assert study_state.edited_since(record, link_ranking=False) is False
    assert study_state.edited_since_cause(record) == RULE
    assert study_state.cause_field("why", record) == {"why": RULE}
    # Without a revision nothing can be said, so no cause is named.
    record["network_revision"] = None
    assert study_state.edited_since(record) is None
    assert study_state.edited_since_cause(record) is None
    assert study_state.cause_field("why", record) == {}


@pytest.mark.parametrize("edit", [False, True])
def test_a_reader_without_the_ranking_ignores_only_the_rule(
    install, monkeypatch, tmp_path, edit
):
    """The solve, the front, the certification and the comparison show nothing
    from the link ranking: the rule does not put them out of date, an edit does."""
    from harness import run_eh
    from routers import compare
    from routers.eh_front import get_eh_front
    from routers.simulation import _state
    from services import dispatch_status, run_gates, study_solve
    from services.adequacy import grid_readiness
    from services.provenance_graph import eh_study as graph
    from services.provenance_graph import runs

    record = install("eh_study", True, edit)
    ctx = PyPSAService.get_active_context()
    monkeypatch.setitem(_state, study_solve.KEY, {"network": object()})
    monkeypatch.setattr(
        dispatch_status,
        "dispatch_status",
        lambda n, **_kw: "none" if n is ctx.network else "fresh",
    )
    assert study_solve.withheld_state() == ("out_of_date" if edit else None)
    assert (study_solve.fallback() is None) is edit

    held = types.SimpleNamespace(
        export_to_netcdf=lambda p: pathlib.Path(p).write_bytes(b"x")
    )
    lock = PyPSAService.get_lock()
    written = study_solve.write_file(
        tmp_path, record, {"network": held}, lock=lock, io_lock=lock
    )
    assert written == ("edited_since_study" if edit else "written")

    monkeypatch.setitem(_state, "eh_front", {"points": []})
    assert get_eh_front()["edited_since_study"] is edit

    monkeypatch.setattr(ctx, "storage_dir", str(tmp_path))
    assert grid_readiness._active_study(tmp_path) == (record, edit)

    monkeypatch.setattr(run_eh, "own_record", lambda _task, _ctx: record)
    env = types.SimpleNamespace(task=None, ctx=ctx)
    assert (run_gates._eh_record(env) is record) is not edit

    assert runs._records(ctx)["study_edited"] is edit
    seen = []
    real = study_state.edited_since
    monkeypatch.setattr(
        study_state,
        "edited_since",
        lambda *a, **k: seen.append(real(*a, **k)) or seen[-1],
    )
    graph.study_graph(graph.read(ctx))
    assert seen and set(seen) == {edit}

    monkeypatch.setattr(study_state, "edited_since", real)
    monkeypatch.setattr(
        compare, "_saved_results_state", lambda _d: {"eh_study_record": record}
    )
    monkeypatch.setattr(compare, "_inherited_marker_changed", lambda *_a: False)
    meta = {"network_revision": record["network_revision"] + edit}
    assert compare._saved_study(tmp_path, meta).state == (
        "out_of_date" if edit else "current"
    )


def test_a_study_run_now_reads_current_on_a_project_with_a_sized_link(
    client, install_network, monkeypatch, session_state, session_ctx
):
    """The runner stamps its record: without the stamp every new study on such
    a project would read out of date the moment it finishes."""
    from tests.test_eh_study_edited_since import _both, _done_study

    _done_study(client, install_network, monkeypatch, session_state, "stamped")
    ctx = session_ctx(client)
    n = ctx.network
    first, second = n.buses.index[:2]
    n.add(
        "Link",
        "sized_tie",
        bus0=first,
        bus1=second,
        p_nom_extendable=True,
        **OUTAGE,
    )
    n.links.at["sized_tie", "p_nom_opt"] = 20.0
    record = session_state(client)["eh_study"]
    # A finished ranking on the record, as `_stage_fmea_top` leaves one.
    record["report"] = copy.deepcopy(RECORDS["eh_study"]["report"])
    assert S.class_b_rule_moved(n) is True
    assert study_state.class_b_rule_moved(record, ctx=ctx) is False
    study, review = _both(client)
    assert study["edited_since_study"] is False
    assert review["edited_since_study"] is False
    del record[S.CLASS_B_RULE_KEY]
    assert _both(client)[0]["edited_since_study_cause"] == RULE


@pytest.mark.parametrize("study", ["fmea_sweep", "eh_study"])
def test_a_record_that_cannot_tell_other_changes_says_so(install, tmp_path, study):
    """A saved project's record from before the sidecar basis was recorded."""
    import routers.results as R

    record = install(study, True, False)
    record["project_dir"] = str(tmp_path)
    record.pop("sidecar_digests", None)
    record[study_state.FRESHNESS_KEY] = study_state.FRESHNESS_STUDY_BASIS
    assert study_state.edited_since(record, link_ranking=False) is None
    assert study_state.edited_since(record) is True
    unknown = f"{RULE}_rest_unknown"
    assert study_state.edited_since_cause(record) == unknown
    modes = R.get_fmea_modes()
    if study == "fmea_sweep":
        assert modes["edited_since_sweep_cause"] == unknown
        return
    assert modes["edited_since_study_cause"] == unknown
    for read in (R.get_eh_study, R.get_eh_reference_design, R.get_eh_review):
        body = read()
        assert body["edited_since_study"] is True, read
        assert body["edited_since_study_cause"] == unknown, read


def test_a_sweep_that_failed_sends_neither_flag_nor_cause(install):
    import routers.results as R

    install("fmea_sweep", True, False)["status"] = "failed"
    modes = R.get_fmea_modes()
    assert modes.get("edited_since_sweep") is None
    assert "edited_since_sweep_cause" not in modes


#: One per way a sweep can end without a row, and what each reader then says.
NO_ROWS = {
    "running": "The check is still running, so there is no ranking yet.",
    "failed": "The check failed, so there is no ranking.",
    "aborted": "The check was stopped before it ranked an outage. A missing outage "
    "is not shown to be harmless.",
    "none checked": "None of the links could be checked, so there is no ranking yet.",
    "none ranked": "The check ended without ranking an outage.",
    "nothing to check": "Nothing was checked: no link has outage data and no stress "
    "scenario is set. This does not mean that the site has no weak point.",
}
#: What to do next, for someone who may edit.
NEXT = {
    "aborted": "Run the check again.",
    "nothing to check": "Enter outage data for a link or set a stress scenario, "
    "then run the check.",
}


@pytest.mark.parametrize("case", NO_ROWS)
def test_a_sweep_without_rows_says_why_to_the_tab_and_the_chat(
    install, monkeypatch, case
):
    """The tab polls while it runs; no rows never reads as "no failure modes"."""
    import routers.results as R
    from routers.results_displayed import fmea_view
    from routers.simulation import _state
    from services.chat_tools import get_adequacy_results

    monkeypatch.setattr(
        "services.adequacy.copt_endpoint.build_copt_payload", lambda *_a, **_k: None
    )
    status = case if case in ("running", "failed", "aborted") else "done"
    left_out = OFF if case == "none checked" else None
    record = install("fmea_sweep", False, False)
    record |= {
        "status": status,
        "rows": [{"failure_mode": None}] if case == "none ranked" else [],
        "error": "why" if case == "failed" else None,
    }
    if left_out:
        record["left_out"] = left_out
    modes = R.get_fmea_modes()
    assert modes["per_mode"] == [] and modes["sweep_status"] == status
    assert modes["sweep_error"] == record["error"]
    assert modes.get("sweep_left_out") == left_out
    assert modes["no_rows"] == NO_ROWS[case]
    assert modes.get("no_rows_next") == NEXT.get(case)
    assert get_adequacy_results("fmea_modes") == modes
    shown = fmea_view()["binding"]["fmea_modes_sha256"]
    del _state["fmea_sweep"]
    assert R.get_fmea_modes().status_code == 204
    assert get_adequacy_results("fmea_modes")["status"] == "no_data"
    assert fmea_view()["binding"]["fmea_modes_sha256"] != shown


def test_a_sweep_with_rows_gives_no_reason_for_none(install):
    import routers.results as R

    install("fmea_sweep", False, False)
    modes = R.get_fmea_modes()
    assert modes["per_mode"] and "no_rows" not in modes


def test_the_workbook_has_no_failure_mode_sheet_for_a_sweep_without_rows(monkeypatch):
    from services.adequacy import copt_endpoint as CE
    from services.results_workbook import views_adequacy as VA

    empty = {"per_mode": [], "source": "live", "sweep_status": "done"}
    monkeypatch.setattr(CE, "build_fmea_modes_payload", lambda *_a, **_k: empty)
    monkeypatch.setattr(VA, "_state", lambda _run: {})
    monkeypatch.setattr(VA, "_fmeca", lambda *_a: (None, ""))
    run = types.SimpleNamespace(context=None, network=None, cfg=None)
    assert VA._fmea(run) is None
