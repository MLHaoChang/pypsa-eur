# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""F8 of E4-02 / E4-03: an energy-hub study stored before the Monte Carlo was
corrected reads out of date, unless its network proves the figures the same."""

import pathlib
import types

import pandas as pd
import pypsa
from types import SimpleNamespace

import numpy as np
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


def test_the_summing_correction_does_not_mark_a_study_made_after_it():
    rec = _record(report={"mc_lole_h": 0.0}, **{R.ENGINE_KEY: 2})
    assert R.outdated(rec, _net(p_nom=33.3)) is False


@pytest.mark.parametrize("odd", ["text", 5, 0, True, 1.5, [1], ["text"], [None]])
def test_a_record_it_cannot_read_counts_as_old(odd):
    reports = [{"pipeline": odd}, {"pipeline": {"stages": odd}}]
    if not isinstance(odd, list):
        reports.append(odd)
    for report in reports:
        assert R.outdated(_record(report=report), None) is True


@pytest.mark.parametrize("key", ["stage", "status"])
@pytest.mark.parametrize("odd", [None, 5, ["front"], np.array(["front", "run"])])
def test_a_step_it_cannot_read_counts_as_old(key, odd):
    step = {"stage": "front", "status": "skipped", key: odd}
    assert R.outdated(_record(report={"pipeline": {"stages": [step]}}), None) is True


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


# ── Revision 5 (E4-13): what "met" left out ───────────────────────────────────


def _passed(verdict="pass", **kw):
    cert = {"certification": {"payload": {"verdict": verdict}}}
    return _record(report={"mc_lole_h": 1.0, "sections": cert}, **kw)


def _ctx(n, folder=None, cfg=None):
    return SimpleNamespace(network=n, storage_dir=folder, solver_state={"solver_config": cfg})


def _behind_a_line(rate):
    n = _net()
    n.loads["bus"] = "c"
    n.add("Line", "cable", bus0="b", bus1="c", s_nom=99.0, x=0.1,
          outage_rate_value=rate, outage_rate_basis="FOR", mttr_hours=5.0)  # fmt: skip
    return n


@pytest.mark.parametrize("made_with", [None, 2, 4])
def test_an_older_pass_with_a_loads_only_feed_left_out_is_marked(made_with):
    stamp = {R.ENGINE_KEY: made_with}
    left_out = _behind_a_line(0.01)
    assert R.outdated(_passed(**stamp), left_out) is True
    assert R.outdated(_passed(**stamp), _behind_a_line(float("nan"))) is False
    assert R.outdated(_passed("fail", **stamp), left_out) is False
    assert R.outdated(_passed(**stamp), None) is True
    damaged = _passed(**stamp)
    damaged["report"]["sections"] = "x"
    assert R.outdated(damaged, left_out) is True
    assert R.outdated(_passed(**{R.ENGINE_KEY: 5}), left_out) is False


def test_a_network_it_cannot_read_spares_no_pass_and_no_certification_is_none():
    assert R.outdated(_passed(**{R.ENGINE_KEY: 2}), object()) is True
    uncertified = _record(report={"mc_lole_h": 1.0}, **{R.ENGINE_KEY: 2})
    assert R.outdated(uncertified, object()) is False


@pytest.mark.parametrize(
    "net, marked",
    [
        (_net, False),
        (lambda: _behind_a_line(float("nan")), False),
        (lambda: _behind_a_line(0.01), True),
        (lambda: object(), True),
        (lambda: None, True),
    ],
)
def test_an_older_loops_met_counts_only_where_nothing_was_left_out(net, marked):
    met = {"status": "met"}
    assert R.loop_outdated(met, _ctx(net())) is marked
    assert R.loop_outdated({**met, R.ENGINE_KEY: 4}, _ctx(net())) is marked
    assert R.loop_outdated({**met, R.ENGINE_KEY: 5}, _ctx(net())) is False
    assert R.loop_outdated({"status": "unreachable"}, _ctx(net())) is False


def test_an_older_loops_met_behind_a_feeder_or_a_grid_that_can_fail_does_not_count():
    from tests.test_adequacy_copt_site import DIESELS, _site
    from tests.test_energy_hub_critical_feeder import _hub_with_one_critical_feeder

    met = {"status": "met"}
    assert R.loop_outdated(met, _ctx(_hub_with_one_critical_feeder())) is True
    tie = dict(link=(12.0, 1.0, 0.02), grid_load=5.0)
    assert R.loop_outdated(met, _ctx(_site(DIESELS, supply=[(30.0, 0.04)], **tie))) is True
    assert R.loop_outdated(met, _ctx(_site(DIESELS, supply=[(500.0, None)], **tie))) is False


def test_a_kept_met_of_a_project_with_groups_or_windows_does_not_count(tmp_path):
    from tests.test_adequacy_maintenance_store import _save as save_windows, _w
    from tests.test_adequacy_ram_inputs import _g, _save

    met = {"status": "met"}
    for name, save in (
        ("groups", lambda d: _save(d, [_g(members=["a", "b"])])),
        ("windows", lambda d: save_windows(d, [_w("a", 0, 5)])),
    ):
        folder = tmp_path / name
        folder.mkdir()
        assert R.loop_outdated(met, _ctx(_net(), str(folder))) is False
        save(folder)
        assert R.loop_outdated(met, _ctx(_net(), str(folder))) is True


def test_the_reports_certification_table_says_what_is_not_counted():
    from services.reports import evidence

    def cells(**payload):
        return str(evidence._t_certification({"verdict": "pass", **payload}))

    assert "Not counted" not in cells(feeder_bound={"pockets": [], "chained": []})
    assert "no outage data" in cells(feeds_without_rate_note="“t1” has no outage data.")
    assert "“t1” out" in cells(feeder_bound={"uncounted_text": "“t1” out"})
