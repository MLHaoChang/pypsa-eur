# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""F8 of E4-02 / E4-03: an energy-hub study stored before the Monte Carlo was
corrected reads out of date, unless its network proves the figures the same."""

import pathlib
import types

import pandas as pd
import pypsa
import pytest

from services import dirty_state, study_state
from services.adequacy import engine_revision as R


def _net(p_nom=100.0, freq="h", rate=0.05, **gen):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8, freq=freq))
    n.add("Bus", "b", carrier="AC")
    n.add("Bus", "c", carrier="AC")
    n.add("Load", "l", bus="b", p_set=50.5)
    n.add(
        "Generator", "g", bus="b", p_nom=p_nom, carrier="genset",
        outage_rate_value=rate, outage_rate_basis="FOR", mttr_hours=50.0, **gen,
    )  # fmt: skip
    # A fractional size without outage data was never summed in 32 bit.
    n.add("Generator", "sun", bus="b", p_nom=33.3, carrier="none")
    return n


def _record(**kw):
    return {
        "study": "eh_study", "status": "done", "network_revision": 0,
        "project_dir": None, "sidecar_digests": {}, "report": {"mc_lole_h": 1.0}, **kw,
    }  # fmt: skip


def test_a_whole_mw_hourly_network_spares_the_record():
    assert R.outdated(_record(), _net()) is False
    half = pd.Series([1.0, 0.5] * 4, index=_net().snapshots)
    assert R.outdated(_record(), _net(p_max_pu=half)) is False
    solved = _net()
    solved.generators["p_nom_opt"] = solved.generators["p_nom"]
    assert R.outdated(_record(), solved) is False


@pytest.mark.parametrize(
    "net",
    [
        lambda: None,
        lambda: object(),  # unreadable
        lambda: _net(freq="3h"),
        lambda: _net(p_nom=float("inf")),  # no size to have added up
        lambda: _net(p_nom=33.3),
        lambda: _net(p_nom=33.3, rate=0.0),  # never fails, still summed
        lambda: _net(p_max_pu=0.333),
        lambda: _net(p_max_pu=pd.Series([1.0] * 7 + [0.333], index=_net().snapshots)),
        lambda: _net(p_nom_extendable=True),
    ],
)
def test_any_doubt_marks_it(net):
    assert R.outdated(_record(), net()) is True


def test_a_solved_size_that_differs_marks_it():
    n = _net()
    n.generators.loc["g", "p_nom_opt"] = 99.5
    assert R.outdated(_record(), n) is True


@pytest.mark.parametrize("rate", [0.01, float("nan")])
def test_a_link_marks_it_with_outage_data_or_without(rate):
    # Without, the two-area engine still summed its import in 32 bit.
    n = _net()
    n.add("Link", "imp", bus0="c", bus1="b", p_nom=100.0, carrier="x",
          outage_rate_value=rate, outage_rate_basis="FOR", mttr_hours=5.0)  # fmt: skip
    assert R.outdated(_record(), n) is True


def _battery_net(tie=100.0, role="grid_import", **bess):
    n = _net()
    n.add(
        "StorageUnit",
        "bess",
        bus="b",
        carrier="battery",
        p_nom=10.0,
        max_hours=4.0,
        **bess,
    )
    if tie is not None:
        n.add("Link", "tie", bus0="c", bus1="b", p_nom=tie, carrier="AC", eh_role=role)
    return n


@pytest.mark.parametrize(
    "net, marked",
    [
        (lambda: None, True),
        (lambda: object(), True),
        (_battery_net, True),
        (lambda: _battery_net(tie=0.0), False),  # the open tie of an island
        (lambda: _battery_net(tie=None), False),  # no sign of a grid
        (lambda: _battery_net(eh_bess_role="load_side"), False),  # serves no hours
        (lambda: _net(p_nom=33.3), False),  # no battery; revision 2 had the rest
    ],
)
def test_the_battery_rule_marks_a_study_of_revision_2(net, marked):
    assert R.outdated(_record(**{R.ENGINE_KEY: 2}), net()) is marked


@pytest.mark.parametrize("made_with, marked", [(6, True), (7, False), (8, False)])
def test_a_later_revision_leaves_the_battery_rules_studies_alone(
    monkeypatch, made_with, marked
):
    """Revision 7 is the battery rule: once a higher one exists, a study made with 7 or 8 has it."""
    monkeypatch.setattr(R, "ENGINE_REVISION", 9)
    assert R.outdated(_record(**{R.ENGINE_KEY: made_with}), _battery_net()) is marked


def test_the_battery_rule_marks_a_study_the_first_correction_spares():
    """A site with a grid supply but no import link: only the unknown connection can change its figures."""
    n = _battery_net(tie=None)
    assert R.outdated(_record(), n) is False
    n.add("Generator", "supply", bus="b", carrier="grid", p_nom=100.0, outage_rate_value=0.0,
          outage_rate_basis="FOR", mttr_hours=5.0)  # fmt: skip
    assert R._unaffected(n) and R.outdated(_record(), n) is True


def test_the_note_on_batteries_needs_a_network_where_the_rule_matters():
    assert R.battery_note_field(_battery_net(), "x") == {"battery_note": "x"}
    assert R.battery_note_field(_net(), "x") == R.battery_note_field(None, "x") == {}


def test_the_words_name_the_battery_rule_only_where_it_can_matter():
    assert R.corrected_text(_net()) == R.corrected_text(None) == R.CORRECTED_TEXT
    assert R.corrected_text(_battery_net()) == f"{R.CORRECTED_TEXT} {R.BATTERY_TEXT}"


def test_the_step_is_read_per_period():
    # 8 h of one period then 8 h of the next: no step is longer than 1 h.
    n = _net()
    t = pd.date_range("2030-01-01", periods=4, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], t]))
    assert R.outdated(_record(), n) is False


@pytest.mark.parametrize(
    "record",
    [
        None,
        {"study": "margin_loop", "report": {"mc_lole_h": 1.0}},
        _record(**{R.ENGINE_KEY: R.ENGINE_REVISION}),
        _record(report=None),
        _record(report={"mc_lole_h": None}),
        _record(report={"pipeline": {"stages": [
            {"stage": "mc_certify", "status": "skipped"},
            {"stage": "ens_solve", "status": "run"}]}}),
    ],
)  # fmt: skip
def test_a_record_without_old_monte_carlo_figures_is_left_alone(record):
    assert R.outdated(record, None) is False


@pytest.mark.parametrize("made_with", [None, 1, "2"])
@pytest.mark.parametrize(
    "report",
    [
        {"mc_lole_h": 0.0},
        {"pipeline": {"stages": [{"stage": "front", "status": "run"}]}},
    ],
)
def test_an_older_or_unreadable_stamp_is_old(made_with, report):
    rec = _record(report=report, **{R.ENGINE_KEY: made_with})
    assert R.outdated(rec, _net(p_nom=33.3)) is True


@pytest.mark.parametrize("made_with, old", [(None, True), (3, True), (4, False)])
def test_an_older_pass_is_old_on_any_network(made_with, old):
    # Revision 3: a pass may rest on an outage the runs hardly held.
    def rec(verdict):
        sections = {"certification": {"payload": {"verdict": verdict}}}
        report = {"mc_lole_h": 1.0, "sections": sections}
        return _record(report=report, **{R.ENGINE_KEY: made_with})

    assert R.outdated(rec("pass"), _net()) is old
    for verdict in ("fail", "inconclusive", None):
        assert R.outdated(rec(verdict), _net()) is False
        # Revision 2's own corrections do not mark a study made with it.
        assert R.outdated(rec(verdict), _net(p_nom=33.3)) is (made_with is None)


@pytest.mark.parametrize("damaged", ["text", ["a"], 3, True])
@pytest.mark.parametrize("key", ["sections", "certification", "payload"])
def test_a_damaged_certification_is_marked_and_raises_nothing(key, damaged):
    report = damaged
    for k in ("payload", "certification", "sections"):
        if k == key or report is not damaged:
            report = {k: report}
    rec = _record(report={"mc_lole_h": 1.0, **report}, **{R.ENGINE_KEY: 2})
    assert R.outdated(rec, _net()) is True


@pytest.mark.parametrize("odd", ["text", 5, 0, True, 1.5, [1], ["text"], [None]])
def test_a_record_it_cannot_read_counts_as_old(odd):
    reports = [{"pipeline": odd}, {"pipeline": {"stages": odd}}]
    if not isinstance(odd, list):
        reports.append(odd)
    for report in reports:
        assert R.outdated(_record(report=report), None) is True


@pytest.mark.parametrize("odd", ["text", 5, True, {"a": 1}, [None, 4], [["x"]]])
def test_the_readers_of_a_studys_steps_survive_odd_values(odd):
    from services.adequacy.eh_review import review_report
    from services.reports import evidence

    for clock in (odd, {"notes": odd, "step_hours": odd}):
        payload = {
            "clock": clock,
            "verdict": "inconclusive",
            "below_floor": True,
            "target_lole_h": 1.0,
            "resolution_floor_h": 52.1,
        }
        assert "Metric" in str(evidence._t_certification(payload))
        section = {"status": "ok", "note": None, "payload": payload}
        assert review_report({"sections": {"certification": section}})


@pytest.fixture
def open_project(monkeypatch):
    """A project at revision 0 whose network is ``ctx.network``."""
    ctx = types.SimpleNamespace(network=_net(p_nom=33.3), network_revision=0,
                                storage_dir=None)  # fmt: skip
    monkeypatch.setattr(study_state.PyPSAService, "get_active_context", lambda: ctx)
    monkeypatch.setattr(dirty_state, "_active", lambda: ctx)
    return ctx


FIELD = {"corrected_since_study": True, "corrected_since_text": R.CORRECTED_TEXT}


STAMPED = {"mc_lole_h": 1.0, "input_stamp": {"digest": "d"}}


@pytest.fixture(autouse=True)
def fingerprint(monkeypatch):
    """What the open project's inputs read as: ``(settled, digest)``."""
    from services.provenance_graph import runs

    now = {"is": (True, "d")}
    monkeypatch.setattr(runs, "settled_input_fingerprint", lambda *_a, **_k: now["is"])
    return now


def test_only_the_network_the_study_read_can_spare_it(open_project, fingerprint):
    open_project.network = _net()
    rec = _record(report=STAMPED)
    assert study_state.corrected_since(rec) is False
    fingerprint["is"] = (True, "other")  # edited since: it proves nothing
    assert study_state.corrected_since(rec) is True
    fingerprint["is"] = (False, None)  # a write in flight: no mark on a guess
    assert study_state.corrected_since(rec) is False
    assert study_state.corrected_since(_record()) is True  # no fingerprint


def test_a_correction_is_not_an_edit(open_project):
    rec = _record(report=STAMPED)
    assert study_state.edited_since(rec) is False
    assert study_state.corrected_since(rec) is True
    assert study_state.corrected_since_field(rec) == FIELD
    # The network the record belongs to can prove it unaffected.
    whole = types.SimpleNamespace(network=_net(), storage_dir=None)
    assert study_state.corrected_since(rec, ctx=whole) is False
    open_project.network = _net()
    assert study_state.corrected_since_field(rec) == {}


def test_a_payload_that_is_none_has_no_correction():
    assert R.corrected_fields(None) == {}


def test_an_edit_and_a_correction_are_both_said(open_project):
    open_project.network_revision = 1
    assert study_state.edited_since(_record()) is True
    assert study_state.corrected_since(_record()) is True


def test_a_new_a_running_or_no_record_is_not_corrected(open_project):
    new = _record(**{R.ENGINE_KEY: R.ENGINE_REVISION})
    for rec in (new, _record(status="running"), None):
        assert study_state.corrected_since(rec) is False
        assert study_state.corrected_since_field(rec) == {}


def test_without_an_open_project_nothing_is_proved(monkeypatch):
    def none():
        raise RuntimeError("no project")

    monkeypatch.setattr(study_state.PyPSAService, "get_active_context", none)
    assert study_state.corrected_since(_record()) is True


@pytest.mark.parametrize("fields", [{}, FIELD])
def test_the_review_and_the_export_carry_the_cause(fields):
    from services.adequacy import eh_report, eh_review

    rec = _record(
        report={
            "archetype": "weak_flexible",
            "pack_hash": "p",
            "assumptions_hash": "a",
        },
        edited_since_study=False,
        **fields,
    )
    body, status = eh_report.eh_reference_design_http_payload({}, rec)
    assert status == 200
    for out in (eh_review.review_latest({}, rec), body):
        assert out["edited_since_study"] is False
        assert {k: out[k] for k in FIELD if k in out} == fields


def test_the_front_words_name_the_cause():
    from services.adequacy import front_words as W

    done = {"status": "done", "result": {}}
    both = W.describe_front(
        {**done, "edited_since_study": True, **FIELD}, "eh_study", 0
    )
    assert both["out_of_date"] == W.CORRECTED_FRONT_TEXT
    edited = W.describe_front({**done, "edited_since_study": True}, "eh_study", 0)
    assert edited["out_of_date"] == W.OUT_OF_DATE_TEXT
    assert W.describe_front(done, "eh_study", 0)["out_of_date"] is None


def test_the_scorecard_row_names_the_cause():
    from services.adequacy import grid_readiness as G

    payload = {"lole_h_per_year": 1.0, "horizon_years": 1.0, "target_lole_h": 3.0,
               "lole_ci": [0.5, 1.5], "verdict": "pass"}  # fmt: skip
    study = _record(report={"sections": {"certification": {"payload": payload}}})

    def note(**kw):
        inp = types.SimpleNamespace(marking=lambda _k: None, eh_study=study, **kw)
        return G._lole_row(inp)

    row = note(study_edited=True, study_corrected=True)
    assert row["verdict"] == "unknown" and R.CORRECTED_TEXT[1:] in row["note"]
    assert "edited" in note(study_edited=True, study_corrected=False)["note"]


def test_the_provenance_graph_names_the_cause(open_project):
    from services.provenance_graph import runs

    def label(**kw):
        edges = []
        b = types.SimpleNamespace(node=lambda _n: None, edge=edges.append)
        runs.add_study(b, True, False, **kw)
        return next(v.label for v in vars(edges[0]).values() if hasattr(v, "label"))

    assert "corrected" in label(corrected=True)
    assert "edited" in label()


def test_every_surface_says_the_same_sentence():
    # The chat reads the field's text; the app and the workbook have their own.
    from services.adequacy import front_words as W

    root = pathlib.Path(__file__).parents[2]
    ts = (root / "frontend/src/utils/correctedStudy.ts").read_text(encoding="utf-8")
    assert f"const CAUSE = '{R.CORRECTED_TEXT}'" in ts
    # The card and the greeting run on after "after".
    said = R.CORRECTED_TEXT.split(" the study ran")[0]
    for name in (
        "CORRECTED_BANNER_TEXT",
        "CORRECTED_AND_EDITED_BANNER_TEXT",
        "CORRECTED_GREETING",
    ):
        assert f"export const {name} =\n  '{said} " in ts
    cause = R.CORRECTED_TEXT[1:]
    assert (
        W.CORRECTED_FRONT_TEXT
        == f"Out of date: a{cause} Run the study again to refresh."
    )


@pytest.mark.parametrize("made_with, old", [(None, True), (3, True), (4, False)])
def test_an_older_study_with_must_stay_on_feeders_is_old_whatever_it_says(
    made_with, old
):
    # Revision 4 (E4-06): such a feeder carries no more than its MW.
    for verdict in ("fail", "inconclusive", None):
        pay = {"verdict": verdict, "critical_feeders": [{"name": "feeder"}]}
        report = {"mc_lole_h": 1.0, "sections": {"certification": {"payload": pay}}}
        rec = _record(report=report, **{R.ENGINE_KEY: made_with})
        assert R.outdated(rec, _net()) is old


def test_the_workbook_drops_the_verdict_of_a_corrected_study(open_project, monkeypatch):
    from routers import results
    from services.adequacy import eh_review, verdict_line

    monkeypatch.setattr(
        eh_review, "review_latest", lambda *_a: {"status": "ok", "summary": {}}
    )
    monkeypatch.setattr(verdict_line, "verdict_line", lambda _r: "Meets 3 h/yr")
    assert results._workbook_verdict({}, _record()) is None
    new = _record(**{R.ENGINE_KEY: R.ENGINE_REVISION})
    assert results._workbook_verdict({}, new) == "Meets 3 h/yr"


def test_the_run_gates_refuse_a_corrected_study(open_project, monkeypatch):
    from harness import run_eh
    from services import run_gates

    env = types.SimpleNamespace(task={}, ctx=open_project)
    rec = _record()
    monkeypatch.setattr(run_eh, "own_record", lambda _t, _c: rec)
    got = run_gates._eh_record(env)
    assert isinstance(got, run_gates.NoEvidence) and "app update" in str(vars(got))
    rec[R.ENGINE_KEY] = R.ENGINE_REVISION
    assert run_gates._eh_record(env) is rec


def test_the_compare_reads_a_corrected_study_out_of_date(monkeypatch, tmp_path):
    from routers import compare

    rec = _record()
    monkeypatch.setattr(
        compare, "_saved_results_state", lambda _d: {"eh_study_record": rec}
    )
    monkeypatch.setattr(compare, "_inherited_marker_changed", lambda *_a: False)
    assert compare._saved_study(tmp_path, {}).state == "out_of_date"
    rec[R.ENGINE_KEY] = R.ENGINE_REVISION
    assert compare._saved_study(tmp_path, {}).state == "current"


# ── The step note on every result that shows a Monte Carlo figure ──────────

CLOCK = {"step_hours": [3.0], "stores_weight_hours": [3.0], "notes": ["Steps of 3 h."]}


def test_the_front_and_the_certification_table_carry_the_step_note():
    from services.adequacy import front
    from services.reports import evidence

    res = {
        "lole_hours": 1.0, "lole_ci": [0.5, 1.5], "eue_mwh": 1.0, "eue_ci": [0.5, 1.5],
        "n_samples": 10, "resolution_floor_h": 0.1,
    }  # fmt: skip
    assert "clock" not in front._mc_record(res, 0.1)
    assert front._mc_record({**res, "clock": CLOCK}, 0.1)["clock"] == CLOCK
    assert "Steps of 3 h." not in str(evidence._t_certification({}))
    assert "Steps of 3 h." in str(evidence._t_certification({"clock": CLOCK}))
