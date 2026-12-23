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
