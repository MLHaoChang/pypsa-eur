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
import threading
import types

import pandas as pd
import pypsa
import pytest

from services import study_state
from services.adequacy import activity as A
from services.adequacy import eh_report as R
from services.adequacy import front_runner, study_rules
from services.adequacy import sweep as S
from services.adequacy.occurrence import refused_list_text
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig, run_simulation
from services.study_chain import _quiet
from tests.test_eh_study_private_context import _record, _run, project  # noqa: F401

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


def test_a_link_the_solver_sized_is_swept_and_its_outage_priced(reset_backend):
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
    first = f"{refused_list_text(refused)}."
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


# ── a link built in stages ───────────────────────────────────────────────


@pytest.mark.parametrize("first_step_retired", [False, True])
def test_a_link_built_in_stages_is_swept_from_the_sizes_that_stand(
    reset_backend, first_step_retired
):
    """Its own build year and lifetime cover its first step only. With that step
    retired before every modelled period the later steps still carry the load."""
    periods = [2040, 2050] if first_step_retired else [2030, 2040]
    n = _net(periods=periods)
    _link(
        n,
        "staged",
        p_nom=0.0,
        p_nom_extendable=True,
        p_nom_max=400.0,
        capital_cost=1.0,
        build_year=2030,
        lifetime=5,
    )
    step = {"p_nom_max": 200.0, "lifetime": 10}
    n.meta["vintage_bounds"] = {"Link": {"staged": {str(p): step for p in periods}}}
    PyPSAService.set_network(n)
    cfg = SolverConfig(voll=3000.0, multi_investment_periods=True)
    status = run_simulation(
        cfg,
        n,
        PyPSAService.get_lock(),
        threading.Event(),
        queue.SimpleQueue(),
        state_update=lambda **_kw: None,
    )
    assert status == ("ok", "optimal")
    sizes = A.ActivityContext(n, "links", A.period_blocks(n.snapshots))
    assert sizes.capacity_by_period("staged", n.links.loc["staged"]) == pytest.approx(
        [LOAD_MW, LOAD_MW]
    )

    assert _swept(n) == ["staged"] and _left_out(n) == {}
    rows, _restore = S.run_class_b_sweep(
        n, PyPSAService.get_lock(), cfg, log_queue=queue.SimpleQueue()
    )
    # The outage takes every step with it: the whole load strands all year.
    assert rows[0]["full_outage_eue_mwh"] == pytest.approx(LOAD_MW * 8760.0, rel=1e-3)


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
    from services.adequacy.copt_endpoint import _live_fmea_modes

    record = _sweep_record(_surface_net())
    assert record["status"] == "done" and record["left_out"] == OFF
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


def test_readiness_leaves_out_the_process_but_not_a_link_the_plan_may_still_size():
    """The tie, a machine of the process and a link without a size: 1 + 3 solves. With one fewer left the study ranks
    the tie and the third link, 1 + 2; with two fewer it ranks none."""
    n = _surface_net(off=False)
    n.add("Bus", "ore", carrier="ore")
    _link(n, "mill")
    n.links.at["mill", "bus1"] = "ore"
    _sized(n, "unsized", 0.0)
    got = [
        (r["prediction"], r["solves"], r["basis"])
        for r in (_ready(n, budget=b) for b in (5, 4, 3))
    ]
    assert got == [
        ("run", 4, "upper_bound"),
        ("run", 3, "upper_bound"),
        ("may_skip_budget", 0, "upper_bound"),
    ]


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
NOTE = (
    "An app update changed which links the outage ranking covers: links sized by "
    "the solver are now included, and links with no capacity or not active are "
    "left out. This study ran before it, so its list of link risks can be wrong. "
    "Run the study again."
)


def _records_net(*, grid=True):
    n = _net()
    _link(n, "tie", p_nom=30.0)
    if grid:
        _sized(n, "grid", 20.0)
    return n


def _note(record, network):
    ctx = types.SimpleNamespace(network=network)
    return study_state.out_of_date_note(record, ctx=ctx)


def _old_study():
    return copy.deepcopy(RECORDS["eh_study"])


def test_an_older_link_ranking_reads_out_of_date_where_the_links_can_differ():
    record = _old_study()
    assert _swept(_records_net()) == ["tie", "grid"]
    assert _note(record, _records_net()) == NOTE
    ctx = types.SimpleNamespace(network=_records_net())
    revision = record["network_revision"]
    assert study_state.edited_since(record, revision=revision, ctx=ctx) is True
    # The same links under both rules: the study stays current.
    plain = _records_net(grid=False)
    assert _note(record, plain) is None
    ctx = types.SimpleNamespace(network=plain)
    assert study_state.edited_since(record, revision=revision, ctx=ctx) is False
    # A link the old sweep took although it is switched off.
    _link(plain, "off", active=False)
    assert _note(record, plain) == NOTE
    # A study run under the rule.
    assert _note({**record, **study_rules.mark()}, _records_net()) is None


def test_a_study_that_found_no_link_to_rank_is_judged_too():
    """Where the only links were solver-sized, the old study ranked none."""
    record = _old_study()
    record["report"]["sections"]["fmea_top"]["payload"] = {"rows": [], "top_n": 5}
    assert _note(record, _records_net()) == NOTE


def test_a_record_without_a_link_ranking_keeps_its_reading():
    record = _old_study()
    del record["report"]["sections"]["fmea_top"]
    assert _note(record, _records_net()) is None
    for other in (
        {"rows": []},
        {"status": "done", "report": None},
        {"report": "cut"},
        {"report": {"sections": [1]}},
        {"report": {"sections": {"fmea_top": [1]}}},
        {"report": {"sections": {"fmea_top": {"payload": None}}}},
        copy.deepcopy(RECORDS["fmea_sweep"]),
    ):
        assert _note(other, _records_net()) is None, other


def test_a_network_that_cannot_be_read_never_raises():
    broken = types.SimpleNamespace(links=_records_net().links)
    for network in (broken, None, object()):
        assert study_rules.outdated(_old_study(), network) is None


def test_the_stored_report_reads_stale_too(project):  # noqa: F811
    n, live, d = project
    report = _run(n, live)

    def fresh(record):
        return R.report_freshness(report, record, live, lambda: _quiet(live))

    current = _record(d, front_runner.study_basis(d)) | study_rules.mark()
    ranking = _old_study()["report"]
    old = _record(d, front_runner.study_basis(d)) | {"report": ranking}
    n.add("Link", "sized", bus0=n.buses.index[0], bus1=n.buses.index[0], **OUTAGE)
    n.links.loc["sized", "p_nom_extendable"] = True
    live.network_revision += 1
    report = _run(n, live)
    assert fresh(old) == {"state": "stale", "reason": "study_rules"}
    assert fresh(current | {"report": ranking})["state"] == "current"
    assert fresh(current)["state"] == "current"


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
    n.add("Link", "sized_tie", bus0=first, bus1=second, p_nom_extendable=True, **OUTAGE)
    n.links.at["sized_tie", "p_nom_opt"] = 20.0
    record = session_state(client)["eh_study"]
    # A finished ranking on the record, as `_stage_fmea_top` leaves one.
    record["report"] = _old_study()["report"]
    study, review = _both(client)
    assert study["edited_since_study"] is False
    assert review["edited_since_study"] is False
    assert "out_of_date_note" not in study
    del record[study_rules.KEY]
    study, _review = _both(client)
    assert study["edited_since_study"] is True
    assert study["out_of_date_note"] == NOTE
