# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-26: a study from before links and stores built in stages counted from their own
build year reads out of date, only in a project that has such sizes."""

from __future__ import annotations

import pytest

from services import study_state
from services.adequacy import eh_report as R
from services.adequacy import front_runner, study_rules
from services.study_chain import _quiet
from tests.test_eh_study_private_context import _record, _run, project  # noqa: F401

NOTE = study_rules.RULES[0].note
STAGED = {"initial_capacity": 0.0, "periods": [{"build_year": 2030, "p_nom_opt": 5.0}]}


def _hold(n, key, cls):
    n.meta[key] = {cls: {"x": STAGED}}


def _done(d, live, *, before_the_rule):
    record = _record(d, front_runner.study_basis(d))
    record["network_revision"] = live.network_revision
    if not before_the_rule:
        record.update(study_rules.mark())
    return record


@pytest.mark.parametrize("key", ["vintage_bounds", "vintage_results"])
@pytest.mark.parametrize("cls", ["Link", "Store"])
def test_an_older_study_of_such_a_project_reads_out_of_date(project, key, cls):  # noqa: F811
    n, live, d = project
    _hold(n, key, cls)
    record = _done(d, live, before_the_rule=True)
    kw = dict(revision=live.network_revision, ctx=live)
    assert study_state.edited_since(record, **kw) is True
    assert study_state.out_of_date_note(record, ctx=live) == NOTE
    # A study run under the rule is current.
    new = _done(d, live, before_the_rule=False)
    assert study_state.edited_since(new, **kw) is False
    assert study_state.out_of_date_note(new, ctx=live) is None


@pytest.mark.parametrize("cls", [None, "Generator", "StorageUnit"])
def test_an_older_study_of_any_other_project_stays_current(project, cls):  # noqa: F811
    n, live, d = project
    if cls:
        _hold(n, "vintage_results", cls)
    record = _done(d, live, before_the_rule=True)
    assert (
        study_state.edited_since(record, revision=live.network_revision, ctx=live)
        is False
    )
    assert study_state.out_of_date_note(record, ctx=live) is None


def test_the_stored_report_says_so_too(project):  # noqa: F811
    n, live, d = project

    def fresh(rep):
        return R.report_freshness(
            rep, _done(d, live, before_the_rule=False), live, lambda: _quiet(live)
        )

    plain = _run(n, live)
    assert (
        study_rules.KEY not in plain.input_stamp
    )  # other projects' stamps stay as they were
    _hold(n, "vintage_results", "Link")
    live.network_revision += 1
    report = _run(n, live)
    assert report.input_stamp[study_rules.KEY] == study_rules.mark()[study_rules.KEY]
    assert fresh(report)["state"] == "current"
    old = {k: v for k, v in report.input_stamp.items() if k != study_rules.KEY}
    assert fresh(report.model_copy(update={"input_stamp": old})) == {
        "state": "stale",
        "reason": "study_rules",
    }


def test_the_routes_give_the_reason(client, install_network):
    from services.pypsa_service import PyPSAService
    from tests.test_energy_hub_study import _ens_bind_network

    n = install_network(_ens_bind_network())
    ctx = PyPSAService.get_active_context()
    base = {
        "status": "done",
        "network_revision": ctx.network_revision,
        "freshness_basis": "study_basis",
        "project_dir": None,
        "sidecar_digests": None,
        "points": [],
        "iterations": [],
    }
    paths = {
        "frontier": "frontier",
        "mc": "mc",
        "coupling_loop": "coupling_loop",
        "margin_loop": "margin_loop",
        "eh_study": "eh_study",
        "front": "front",
    }
    served = 0
    for key, path in paths.items():
        ctx.solver_state[key] = {**base, "study": key}
        res = client.get(f"/api/results/{path}")
        if res.status_code != 200:
            continue
        served += 1
        assert "out_of_date_note" not in res.json(), key
        _hold(n, "vintage_results", "Link")
        body = client.get(f"/api/results/{path}").json()
        assert body["edited_since_study"] is True, key
        assert body["out_of_date_note"] == NOTE, key
        n.meta.pop("vintage_results")
    assert served == len(paths)


def test_compare_reads_the_other_project_s_own_network(project, tmp_path, monkeypatch):  # noqa: F811
    from routers import compare

    n, live, d = project
    record = {**_done(d, live, before_the_rule=True), "report": {}}
    monkeypatch.setattr(
        compare, "_saved_results_state", lambda _: {"eh_study_record": record}
    )
    monkeypatch.setattr(compare, "_inherited_marker_changed", lambda *a: False)
    meta = {"network_revision": live.network_revision}
    assert compare._saved_study(d, meta, n).state == "current"
    other = n.copy()
    _hold(other, "vintage_results", "Store")
    assert compare._saved_study(d, meta, other).state == "out_of_date"


def test_each_rule_speaks_for_itself_and_may_read_the_record_alone(
    project,  # noqa: F811
    monkeypatch,
):
    n, live, d = project
    spare = study_rules.Rule(
        "spares", lambda rec, _n: "table" in rec, "Spares moved. Run the study again."
    )
    record = _done(d, live, before_the_rule=False)
    monkeypatch.setattr(study_rules, "RULES", (*study_rules.RULES, spare))
    assert study_state.out_of_date_note(record, ctx=live) is None
    record["table"] = []
    assert study_state.out_of_date_note(record, ctx=live) == spare.note
    record.update(study_rules.mark())
    assert study_state.out_of_date_note(record, ctx=live) is None


def test_the_chat_s_words_for_a_front_start_with_out_of_date():
    from services.adequacy.front_words import OUT_OF_DATE_TEXT, describe_front

    record = {"status": "done", "edited_since_study": True}
    assert describe_front(record, "front", 1)["out_of_date"] == OUT_OF_DATE_TEXT
    words = describe_front({**record, "out_of_date_note": NOTE}, "front", 1)
    assert words["out_of_date"] == f"Out of date: {NOTE}"


def _case(**line):
    """A case as the app stores it, with one line; by default one on the capacity of the link "tie"."""
    from models.business_case import LineItem
    from services.business_case.linked_outputs import CATALOGUE_VERSION
    from services.business_case.runner import BusinessCaseConfig

    base = {
        "name": "fee",
        "kind": "revenue",
        "category": "capacity_payment",
        "unit": "kW_year",
        "quantity_source": f"linked:capacity.Link.tie@{CATALOGUE_VERSION}",
        "price": 50.0,
        "escalation": "opex",
    }
    made = LineItem.model_validate({**base, **line})
    raw = {"inputs": {"lines": [made.model_dump(mode="json")]}}
    BusinessCaseConfig.model_validate(raw)
    return raw


def _case_state(stored, raw, network):
    from services.business_case.runner import config_digest, staleness

    stored = {
        "inputs_digest": config_digest(raw),
        "ic_assumptions_hash": "ic",
        **stored,
    }
    return staleness(stored, inputs_raw=raw, ic_current=("ic", None), network=network)


def test_a_business_case_priced_on_a_staged_link_from_before_reads_out_of_date(project):  # noqa: F811
    n, _live, _d = project
    assert _case_state({}, _case(), n)["stale"] is False  # no such link
    n.meta["vintage_results"] = {"Link": {"tie": STAGED}}
    assert _case_state({}, _case(), n) == {
        "present": True,
        "stale": True,
        "changed": ["app_update"],
        "reason": "app_update",
    }
    assert _case_state(study_rules.mark(), _case(), n)["stale"] is False
    # A case that does not read that link's size keeps its figures.
    other = _case(quantity_source="linked:capacity.Link.tie2@1")
    assert _case_state({}, other, n)["stale"] is False
    typed = _case(quantity_source="typed", quantity=1.0)
    assert _case_state({}, typed, n)["stale"] is False


def test_the_workbook_says_why_in_words():
    from services.results_workbook.business_case import business_case_text

    text = business_case_text({"x": 1}, {"stale": True, "changed": ["app_update"]})
    assert text.startswith(
        "Out of date: an app update now counts links built in stages"
    )
    assert "app_update" not in text


def test_a_refused_apply_of_a_front_row_gives_the_reason(project, monkeypatch):  # noqa: F811
    from fastapi import HTTPException

    from services.pypsa_service import PyPSAService

    n, live, d = project
    _hold(n, "vintage_results", "Link")
    monkeypatch.setattr(PyPSAService, "get_active_context", lambda: live)
    record = {**_done(d, live, before_the_rule=True), "result": {"rows": []}}
    with pytest.raises(HTTPException) as refused:
        front_runner._apply_rows(record, 0, live.network_revision)
    assert (refused.value.status_code, refused.value.detail) == (409, NOTE)


def test_the_run_s_check_gives_the_reason(project, monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    from harness import run_eh
    from services import run_gates

    n, live, d = project
    _hold(n, "vintage_results", "Link")
    record = _done(d, live, before_the_rule=True)
    monkeypatch.setattr(run_eh, "own_record", lambda *_: record)
    got = run_gates._eh_record(SimpleNamespace(task=None, ctx=live))
    assert (got.value, got.reason) == ("inputs_changed", NOTE)


def test_the_fmea_gives_the_reason_for_the_study_and_for_the_sweep(
    client, install_network, monkeypatch
):
    from types import SimpleNamespace

    from services.adequacy import eh_report
    from services.pypsa_service import PyPSAService
    from tests.test_energy_hub_study import _ens_bind_network

    n = install_network(_ens_bind_network())
    ctx = PyPSAService.get_active_context()
    done = {
        "status": "done",
        "network_revision": ctx.network_revision,
        "freshness_basis": "study_basis",
        "project_dir": None,
        "sidecar_digests": None,
    }
    url = "/api/results/fmea_modes"
    # The live rows, with a finished sweep.
    ctx.solver_state["fmea_sweep"] = {**done, "per_mode": [], "finished_at": 1.0}
    body = client.get(url).json()
    assert body["source"] == "live"
    assert "sweep_out_of_date_note" not in body
    _hold(n, "vintage_results", "Link")
    assert client.get(url).json()["sweep_out_of_date_note"] == NOTE
    # The study's rows, newer than the sweep.
    ctx.solver_state["eh_study"] = {**done, "report": {}, "finished_at": 2.0}
    section = SimpleNamespace(payload={})
    report = SimpleNamespace(sections={"fmea_top": section}, notes=[])
    monkeypatch.setattr(eh_report, "load_eh_report", lambda _state: report)
    monkeypatch.setattr(
        "services.reports.evidence.fmea_top_modes", lambda _p: [{"mode": "m"}]
    )
    body = client.get(url).json()
    assert body["source"] == "eh_study"
    assert body["out_of_date_note"] == NOTE
    assert body["sweep_out_of_date_note"] == NOTE
    n.meta.pop("vintage_results")
    body = client.get(url).json()
    assert "out_of_date_note" not in body and "sweep_out_of_date_note" not in body


def test_the_business_case_route_reads_the_project_s_own_links(
    client, install_network, monkeypatch
):
    from routers import results
    from services.business_case.runner import config_digest
    from tests.test_energy_hub_study import _ens_bind_network

    n = install_network(_ens_bind_network())
    monkeypatch.setattr(results, "_bc_raw", lambda: _case())
    monkeypatch.setattr(
        results,
        "_state",
        {"investment_case_report": {"assumptions_hash": "ic"}, "solver_config": None},
    )
    stored = {"inputs_digest": config_digest(_case()), "ic_assumptions_hash": "ic"}
    case_key = (("ic", {}), None)
    assert results._bc_staleness_now(stored, case_key)["stale"] is False
    n.meta["vintage_results"] = {"Link": {"tie": STAGED}}
    assert results._bc_staleness_now(stored, case_key)["changed"] == ["app_update"]


def test_one_reason_for_a_front_that_a_correction_and_a_rule_reach():
    """The correction of the Monte Carlo (#3111) speaks first, then a rule's reason, then the edit."""
    from services.adequacy import front_words as W

    record = {"status": "done", "edited_since_study": True, "out_of_date_note": NOTE}
    both = {**record, "corrected_since_study": True}
    assert (
        W.describe_front(both, "eh_front", 1)["out_of_date"] == W.CORRECTED_FRONT_TEXT
    )
    assert (
        W.describe_front(record, "eh_front", 1)["out_of_date"] == f"Out of date: {NOTE}"
    )
    edited = {"status": "done", "edited_since_study": True}
    assert W.describe_front(edited, "eh_front", 1)["out_of_date"] == W.OUT_OF_DATE_TEXT


def _typed(n, component="generators", **values):
    """Every asset of ``component`` is a gas unit of the library, with ``values`` typed on it."""
    df = getattr(n, component)
    for column, value in {
        "carrier": "gas",
        "outage_rate_value": None,
        **values,
    }.items():
        df[column] = value


def test_an_older_study_with_a_repair_time_typed_alone_reads_out_of_date(project):  # noqa: F811
    n, live, d = project
    _typed(n, mttr_hours=500.0)
    old = _done(d, live, before_the_rule=True)
    note = study_state.out_of_date_note(old, ctx=live)
    assert note.startswith("An app update now uses the repair time of an asset")
    assert note.endswith("Run the study again.")
    assert study_state.edited_since(old, revision=live.network_revision, ctx=live)
    # One from after the first rule and before this one, too; a new one not.
    assert (
        study_state.out_of_date_note(
            {**old, study_rules.KEY: [study_rules.STAGED]}, ctx=live
        )
        == note
    )
    new = _done(d, live, before_the_rule=False)
    assert study_state.out_of_date_note(new, ctx=live) is None


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"mttr_hours": 500.0, "outage_rate_value": 0.05},
        {"mttr_hours": 0.0},
        {"mttr_hours": float("inf")},
        {"mttr_hours": 500.0, "carrier": "no such carrier"},
        {"mttr_hours": 500.0, "outage_range": "ball_mill"},
        {"mttr_hours": 500.0, "p_max_pu": 0.9, "p_max_pu_includes_outages": True},
    ],
    ids=[
        "nothing",
        "own rate",
        "0 h",
        "infinity",
        "unknown carrier",
        "range",
        "in availability",
    ],
)
def test_a_study_whose_figures_stay_the_same_stays_current(project, values):  # noqa: F811
    n, live, d = project
    if "p_max_pu" in values:
        n.generators_t.p_max_pu = n.generators_t.p_max_pu.iloc[:, :0]
    _typed(n, **values)
    old = _done(d, live, before_the_rule=True)
    assert study_state.out_of_date_note(old, ctx=live) is None


@pytest.mark.parametrize("component", ["storage_units", "stores", "links"])
def test_a_storage_s_repair_time_marks_nothing_and_a_link_s_does(component):
    import pypsa

    n = pypsa.Network()
    n.add("Bus", ["a", "b"])
    n.add("StorageUnit", "s", bus="a")
    n.add("Store", "e", bus="a")
    n.add("Link", "k", bus0="a", bus1="b")
    _typed(n, component, mttr_hours=500.0)
    assert study_rules.own_repair_time_alone({}, n) is (component == "links")
    assert study_rules.own_repair_time_alone({}, None) is False


@pytest.mark.parametrize("hours", [None, 0.0])
def test_an_older_study_with_a_rate_and_no_repair_time_reads_out_of_date(
    project,  # noqa: F811
    hours,
):
    """E4-12: it ran with outages of one hour."""
    n, live, d = project
    _typed(n, carrier="own plant", outage_rate_value=0.05, mttr_hours=hours)
    old = _done(d, live, before_the_rule=True)
    note = study_state.out_of_date_note(old, ctx=live)
    assert note.startswith(
        "An app update now asks for a repair time beside every outage rate."
    )
    assert note.endswith("Enter the repair times and run the study again.")
    before_this = {
        **old,
        study_rules.KEY: [study_rules.STAGED, study_rules.REPAIR_TIME],
    }
    assert study_state.out_of_date_note(before_this, ctx=live) == note


@pytest.mark.parametrize(
    "values, marked",
    [
        ({"carrier": "own plant", "outage_rate_value": 0.05}, True),
        ({"outage_rate_value": 0.05, "mttr_hours": 0.0}, True),
        ({"outage_rate_value": 0.05}, False),  # the library's repair time
        ({"outage_rate_value": 0.05, "mttr_hours": 5.0}, False),
        ({"outage_rate_value": 0.0}, False),
        ({}, False),  # the library's rate and its repair time
        ({"carrier": "no such carrier"}, False),  # no rate at all
    ],
)
@pytest.mark.parametrize(
    "component", ["generators", "links", "storage_units", "stores"]
)
def test_only_a_unit_or_link_without_its_repair_time_marks(component, values, marked):
    """A storage's rate is a loss of capacity: the studies read no repair time for it."""
    import pypsa

    n = pypsa.Network()
    n.add("Bus", ["a", "b"])
    n.add("Generator", "g", bus="a")
    n.add("StorageUnit", "s", bus="a")
    n.add("Store", "e", bus="a")
    n.add("Link", "k", bus0="a", bus1="b")
    _typed(n, component, **values)
    assert study_rules.rate_without_repair_time({}, n) is (
        marked and component in ("generators", "links")
    )
    assert study_rules.rate_without_repair_time({}, None) is False


def test_an_older_study_with_a_repair_under_a_step_reads_out_of_date(project):  # noqa: F811
    n, live, d = project
    _typed(n, outage_rate_value=0.05, mttr_hours=0.487)
    old = _done(d, live, before_the_rule=True)
    note = study_state.out_of_date_note(old, ctx=live)
    assert note.startswith(
        "Since an app update, an asset with short repairs fails as often as you entered. "
    )
    assert note.endswith("Run the study again.")


@pytest.mark.parametrize(
    "hours, freq, rate, marked",
    [
        (0.487, "h", 0.05, True),
        (1.0, "h", 0.05, False),
        (1.0, "2h", 0.05, True),
        (2.0, "2h", 0.05, False),
        (0.487, "h", 0.0, False),
        (None, "h", 0.05, False),  # its own rule, or the library's hours
    ],
)
def test_only_a_repair_shorter_than_the_step_marks(hours, freq, rate, marked):
    import pandas as pd
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq=freq))
    n.snapshot_weightings.loc[:, :] = 2.0 if freq == "2h" else 1.0
    n.add("Bus", "a")
    n.add("Generator", "g", bus="a")
    _typed(n, outage_rate_value=rate, mttr_hours=hours)
    assert study_rules.repair_shorter_than_a_step({}, n) is marked
    assert study_rules.repair_shorter_than_a_step({}, None) is False
