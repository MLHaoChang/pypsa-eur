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
from services.adequacy import metrics


def _net(p_nom=100.0, freq="h", rate=0.05, **gen):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8, freq=freq))
    n.add("Bus", "b", carrier="AC")
    n.add("Bus", "c", carrier="AC")
    n.add("Load", "l", bus="b", p_set=50.5)
    n.add(
        "Generator", "g", bus="b", p_nom=p_nom, carrier="none",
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
        n.add("Generator", "grid", bus="c", p_nom=500.0, carrier="grid")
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
        (lambda: _net(p_nom=33.3), False),  # no battery; revision 6 had the rest
    ],
)
def test_the_battery_rule_marks_a_study_of_the_revision_before_it(net, marked):
    assert R.outdated(_record(**{R.ENGINE_KEY: 6}), net()) is marked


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
    record = _record(**{R.ENGINE_KEY: 6})
    assert R.battery_cause(record, _net()) == R.battery_cause(record, None) == ""
    assert R.battery_cause(record, _battery_net()) == R.BATTERY_TEXT
    assert R.battery_cause(_record(**{R.ENGINE_KEY: 7}), _battery_net()) == ""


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


@pytest.mark.parametrize("by_period", [{"ALL": {}}, {"2030": {}, "2035": {}}, None])
@pytest.mark.parametrize(
    "made_with, old", [(None, True), (5, True), (11, True), (12, False)]
)
def test_an_older_verdict_is_old_on_any_network(made_with, by_period, old):
    # Revision 12 (E4-32): each verdict was taken after a fixed number of draws.
    def rec(verdict):
        payload = {"verdict": verdict, "by_period": by_period}
        sections = {"certification": {"payload": payload}}
        report = {"mc_lole_h": 1.0, "sections": sections}
        return _record(report=report, **{R.ENGINE_KEY: made_with})

    for verdict in ("pass", "fail", "inconclusive"):
        assert R.outdated(rec(verdict), _net()) is old
    # Without a goal nothing was judged.
    assert R.outdated(rec(None), _net()) is False
    # Revision 2's own corrections do not mark a study made with it.
    assert R.outdated(rec(None), _net(p_nom=33.3)) is (made_with is None)


def _named_like_a_bus(load, bus):
    """``_net`` with a hydrogen bus "tank" and a load called ``load`` on ``bus``;
    "b" and "c" are electric. A load counts by its bus (E1-46)."""
    n = _net()
    n.add("Bus", "tank", carrier="H2")
    n.add("Load", load, bus=bus, p_set=1.0)
    return n


@pytest.mark.parametrize(
    "load, bus, old",
    [
        ("tank", "b", True),
        ("c", "tank", True),
        ("c", "b", False),
        ("pump", "tank", False),
    ],
)
@pytest.mark.parametrize("made_with", [None, 3, 16])
def test_a_load_named_like_a_bus_of_another_carrier_marks_it(load, bus, old, made_with):
    # Revision 17 (E4-50): the load stood for the bus of its name.
    n = _named_like_a_bus(load, bus)
    assert metrics.name_clash(n) is old
    rec = _record(**{R.ENGINE_KEY: made_with})
    # A study without a Monte Carlo has other figures by bus.
    plain = {**rec, "report": {"achieved_ens_permyriad": 1.0}}
    if old or made_with == 16:  # an older one has other reasons too
        assert R.outdated(rec, n) is old
    assert R.outdated(plain, n) is old
    assert R.outdated({**rec, "report": None}, n) is False


def test_a_name_clash_is_marked_only_with_the_network_at_hand(monkeypatch):
    clash = _named_like_a_bus("tank", "b")
    made_with_it = _record(**{R.ENGINE_KEY: 17})
    assert R.outdated(made_with_it, clash) is False
    monkeypatch.setattr(R, "ENGINE_REVISION", 99)  # nor does a later correction
    assert R.outdated(made_with_it, clash) is False
    plain = {"achieved_ens_permyriad": 1.0}  # no Monte Carlo: no other reason
    before = _record(report=plain, **{R.ENGINE_KEY: 16})
    assert R.outdated(before, clash) is True
    for n in (None, object()):
        assert R.outdated(before, n) is False


def test_the_open_project_marks_a_study_with_a_name_clash(open_project):
    rec = _record(report=STAMPED, **{R.ENGINE_KEY: 16})
    assert study_state.corrected_since(rec) is False
    open_project.network = _named_like_a_bus("tank", "b")
    assert study_state.corrected_since(rec) is True


@pytest.mark.parametrize("damaged", ["text", ["a"], 3, True])
@pytest.mark.parametrize("key", ["sections", "certification", "payload"])
def test_a_damaged_certification_is_marked_and_raises_nothing(key, damaged):
    report = damaged
    for k in ("payload", "certification", "sections"):
        if k == key or report is not damaged:
            report = {k: report}
    rec = _record(report={"mc_lole_h": 1.0, **report}, **{R.ENGINE_KEY: 2})
    assert R.outdated(rec, _net()) is True


@pytest.mark.parametrize("made_with", [10, 11, 12])
def test_a_study_from_before_the_open_path_rule_is_old_only_where_it_matters(
    made_with,
):
    # Revision 13 (E4-38): some supply has no open path to a load, or loads lie apart.
    from tests import test_supply_connected

    def hand_case(*a, **kw):
        n = test_supply_connected.hand_case(*a, **kw)
        n.generators["start_failure_rate"] = 0.0
        return n

    rec = _record(**{R.ENGINE_KEY: made_with})
    assert R.outdated(rec, hand_case(1.0)) is False
    assert R.outdated(rec, hand_case(0.0)) is True
    assert R.outdated(rec, hand_case(1.0, role=True)) is False
    assert R.outdated(rec, hand_case(0.0, role=True)) is True
    apart = _net()
    apart.add("Load", "camp", bus="c", p_set=1.0)
    assert R.outdated(rec, apart) is True
    assert R.outdated(rec) is True  # no network at hand proves nothing
    now = _record(**{R.ENGINE_KEY: R.ENGINE_REVISION})
    assert R.outdated(now, hand_case(0.0)) is False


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


@pytest.mark.parametrize("made_with, old", [(None, True), (8, True), (9, False)])
def test_an_older_study_with_must_stay_on_feeders_is_old_without_a_goal_too(
    made_with, old
):
    # Revision 4 (E4-06): such a feeder carries no more than its MW; revision 9
    # (E4-28): neither does what goes back to the hub.
    # Without a goal, so that no verdict marks it (revision 12).
    pay = {"verdict": None, "critical_feeders": [{"name": "feeder"}]}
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
    assert compare._saved_study(tmp_path, {}, pypsa.Network()).state == "out_of_date"
    rec[R.ENGINE_KEY] = R.ENGINE_REVISION
    assert compare._saved_study(tmp_path, {}, pypsa.Network()).state == "current"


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


def _staged_net():
    """Two periods, and a unit without a build year whose lifetime is entered."""
    n = _net()
    hours = pd.date_range("2030-01-01", periods=4, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], hours]))
    n.investment_periods = [2030, 2040]
    n.generators.loc["g", "lifetime"] = 25.0
    return n


@pytest.mark.parametrize("made_with, old", [(None, True), (9, True), (10, False)])
def test_an_older_study_with_storage_and_a_week_for_the_year_is_old(made_with, old):
    # Revision 10 (E4-35): storage no longer starts such a week full.
    def net(weight, store=True):
        n = _net()
        n.snapshot_weightings.loc[:] = weight
        if store:
            n.add("StorageUnit", "battery", bus="b", p_nom=5.0, max_hours=2.0)
        return n

    rec = _record(**{R.ENGINE_KEY: made_with})
    assert R.outdated(rec, net(1095.0)) is old
    assert R.outdated(rec, net(1095.0, store=False)) is False
    assert R.outdated(rec, net(1.0)) is False
    assert R.outdated(rec, None)  # revision 13 wants to see the network too


def test_a_store_alone_is_storage_too():
    n = _net()
    n.snapshot_weightings.loc[:] = 4.0
    n.add("Store", "tank", bus="b", e_nom=20.0)
    assert R.outdated(_record(**{R.ENGINE_KEY: 9}), n)


def _two_batteries(control="automatic", role="grid_import", **second):
    n = _battery_net(role=role, relief_control=control)
    n.add("StorageUnit", "second", bus="b", p_nom=10.0, **{"max_hours": 4.0} | second)
    return n


def test_only_several_batteries_with_a_control_mark_a_study_for_the_order(monkeypatch):
    """E4-60: made after every earlier correction, and the later ones have nothing to say here."""
    monkeypatch.setattr(R, "_proved", lambda rule, n: True)
    from services.solver.split_storage import migrate_storage_unit

    old = _record(report={"mc_lole_h": 1.0}, **{R.ENGINE_KEY: 15})
    assert R.outdated(old, _two_batteries())
    assert R.outdated(old, _two_batteries(control="", relief_control="automatic"))
    assert not R.outdated(old, _two_batteries(control="none"))
    assert not R.outdated(old, _battery_net(relief_control="automatic"))
    alone, split = _two_batteries(), _two_batteries()
    alone.remove("Link", "tie")  # off the grid, with nothing left that hints at one
    alone.remove("Generator", "grid")
    assert not R.outdated(old, alone)
    for name in ("bess", "second"):
        migrate_storage_unit(split, name)
    assert R.outdated(old, split) and split.storage_units.empty
    assert not R.outdated(old, None)
    # A study that was refused has no hours, but its stage ran.
    refused = {
        "mc_lole_h": None,
        "pipeline": {"stages": [{"stage": "mc_certify", "status": "run"}]},
    }
    assert R.outdated(_record(report=refused, **{R.ENGINE_KEY: 15}), _two_batteries())


def test_every_revision_has_its_rule(monkeypatch):
    """The number follows the merge order, and git may show no conflict where two branches raise it: a revision
    without a study that it alone marks is a rule lost on the way. Add yours here."""

    def passed(*periods):
        payload = {"verdict": "pass", "by_period": {p: {} for p in periods}}
        sections = {"certification": {"payload": payload}}
        return {"mc_lole_h": 1.0, "sections": sections}

    fed = {
        "certification": {
            "payload": {"verdict": None, "critical_feeders": [{"name": "f"}]}
        }
    }
    week = _net()
    week.snapshot_weightings.loc[:] = 1095.0
    week.add("StorageUnit", "battery", bus="b", p_nom=5.0, max_hours=2.0)
    linked = _net()
    linked.add("Bus", "grid side")
    linked.add("Link", "tie", bus0="grid side", bus1=linked.buses.index[0])
    shut = _net()
    shut.add("Bus", "far", carrier="AC")
    shut.add("Link", "shut", bus0="far", bus1="b", p_max_pu=0.0, carrier="AC")
    shut.generators.loc[shut.generators.index[0], "bus"] = "far"
    camp = _net()
    camp.add("Bus", "grid side", carrier="AC")
    camp.add("Generator", "grid", bus="grid side", p_nom=500.0, carrier="grid")
    camp.add(
        "Link",
        "tie",
        bus0="grid side",
        bus1="b",
        p_nom=100.0,
        carrier="AC",
        eh_role="grid_import",
    )
    camp.add("Load", "camp", bus="c", p_set=5.0)
    sets = _net()
    sets.generators["carrier"] = "diesel"
    rated = _net()
    rated.add("Bus", "far")
    rated.add("Line", "feed", bus0=rated.buses.index[0], bus1="far", s_nom=20.0, x=0.1)
    rated.lines["outage_rate_value"], rated.lines["outage_rate_basis"] = 0.01, "FOR"
    marked_by = {
        2: ({"mc_lole_h": 1.0}, _net(p_nom=33.3)),
        5: ({"mc_lole_h": 1.0}, linked),
        7: ({"mc_lole_h": 1.0}, _battery_net()),
        8: ({"mc_lole_h": 1.0}, _net(p_nom_mod=25.0)),
        9: ({"mc_lole_h": 1.0, "sections": fed}, _net()),
        10: ({"mc_lole_h": 1.0}, week),
        12: (passed("ALL"), _net()),
        13: ({"mc_lole_h": 1.0}, shut),
        14: ({"mc_lole_h": 1.0}, camp),
        15: ({"mc_lole_h": 1.0}, _staged_net()),
        16: ({"mc_lole_h": 1.0}, _two_batteries()),
        17: ({"mc_lole_h": 1.0}, _named_like_a_bus("tank", "b")),
        18: ({"archetype": "weak_flexible"}, _two_imports(p_max_pu=0.5)),
        19: ({"mc_lole_h": 1.0}, sets),
        20: (passed("ALL"), rated),
    }
    # 12 marks every verdict and 9 every study with must-stay-on feeders, so 3, 4, 6
    # and 11 mark no study alone any more.
    gone = {3, 4, 6, 11}
    assert set(marked_by) == set(range(2, R.ENGINE_REVISION + 1)) - gone
    # Each rule names its own number: a later revision marks no study again.
    monkeypatch.setattr(R, "ENGINE_REVISION", R.ENGINE_REVISION + 1)
    for revision, (report, net) in marked_by.items():
        for made_with, old in ((revision - 1, True), (revision, False)):
            rec = _record(report=report, **{R.ENGINE_KEY: made_with})
            assert R.outdated(rec, net) is old, (revision, made_with)


def test_only_a_plant_that_splits_marks_a_study(tmp_path):
    """The size can come from the build step, the solver settings or the island settings (E4-56)."""
    old = _record(report={"mc_lole_h": 1.0}, **{R.ENGINE_KEY: 6})
    assert not R.outdated(old, _net(p_nom_mod=100.0))
    assert R.outdated(old, _net(p_nom_mod=50.0))
    assert not R.outdated(old, _net(p_nom_mod=50.0, rate=0.0))
    assert R.outdated(old, _net(p_nom_mod=500.0, p_nom_extendable=True))

    def project(**sizes):
        state = {"solver_config": types.SimpleNamespace(firm_power_unit_mw=sizes)}
        return types.SimpleNamespace(solver_state=state, storage_dir=None)

    assert R.outdated(old, _net(), project(g=25.0))
    assert not R.outdated(old, _net(), project(g=100.0))
    (tmp_path / "island_config.json").write_text("{")
    assert R.outdated(
        old, _net(), types.SimpleNamespace(solver_state={}, storage_dir=tmp_path)
    )


def test_a_staged_pass_names_the_rule_as_the_cause():
    sections = {
        "certification": {
            "payload": {"verdict": "pass", "by_period": {"2030": {}, "2035": {}}}
        }
    }
    staged = {"report": {"mc_lole_h": 1.0, "sections": sections}}
    assert R.cause_text(staged) == f"{R.CORRECTED_TEXT} {R.STAGES_TEXT}"
    # A study that already judged each period is marked for another reason.
    assert R.cause_text({**staged, R.ENGINE_KEY: 6}) == R.CORRECTED_TEXT
    assert R.cause_text({"report": {"mc_lole_h": 1.0}}) == R.CORRECTED_TEXT
    assert R.STAGES_TEXT in R.cause_text({**staged, R.ENGINE_KEY: 5})


@pytest.mark.parametrize(
    "by_period, named",
    [({"ALL": {}}, False), ({}, True), ([1], True), (None, True)],
)
def test_only_a_pass_of_several_or_unknown_periods_names_the_rule(by_period, named):
    payload = {"verdict": "pass", "by_period": by_period}
    sections = {"certification": {"payload": payload}}
    record = {"report": {"mc_lole_h": 1.0, "sections": sections}}
    assert (R.STAGES_TEXT in R.cause_text(record)) is named


# ── a changed end of an assumed range ─────────────────────────────────────


def _ranged(key="battery"):
    from services.adequacy import assumed_ranges as A

    n = _net()
    n.generators["outage_range"] = [key, ""]
    return _record(**{R.ENGINE_KEY: R.ENGINE_REVISION, A.RECORD_KEY: A.ends_used(n)})


def test_only_a_study_that_used_a_changed_end_is_out_of_date(monkeypatch):
    from services.adequacy import assumed_ranges as A

    used, other = _ranged(), _ranged("grinding_mill")
    assert used[A.RECORD_KEY] == {"battery": [2.0, 5.0, 8.0, 126.0]}
    assert not R.outdated(used) and not R.outdated(other)
    battery = A.CLASSES["battery"]
    changed = A.MachineClass("Battery", A.Range(battery.range.good, None), "p. 1")
    monkeypatch.setitem(A.CLASSES, "battery", changed)
    assert R.outdated(used, _net()) and not R.outdated(other, _net())
    monkeypatch.delitem(A.CLASSES, "battery")
    assert R.outdated(used)
    assert not R.outdated({**used, "report": {"mc_lole_h": None}})  # nothing to correct


def test_a_study_of_the_first_kinds_of_machine_keeps_its_figures_and_is_not_marked(
    monkeypatch,
):
    """Recorded from bc0f3e6c, before parks and the template values came in: the same draws, so the same figures to the
    last digit, and no reason to mark such a study."""
    from services.adequacy import assumed_ranges as A
    from services.adequacy import range_certificate

    from tests.test_adequacy_range_certificate import _certificate, _hub

    n = _hub(local0="battery", local1="grinding_mill")
    # 2,000 draws at the first look, as many as were recorded; the goal is far away, so there is no second one.
    monkeypatch.setattr(range_certificate, "CASE_DRAWS", 256_000)
    cert = _certificate(n, target=5000.0, mc_draws=2000)
    said = cert["assumed_ranges"]
    assert (cert["verdict"], cert["n_samples"]) == ("pass", 2000)
    assert (cert["lole_h_per_year"], cert["eue_mwh"]) == (81.83821428571427, 156.95)
    # The good case is drawn further, here as far as a study without ranges (E4-32): both out at once, 0.00114 x 0.00384 x 8,760 h.
    assert said["good_case"]["lole_h_per_year"] == pytest.approx(0.0384, abs=0.003)
    assert said["bad_case"]["lole_h_per_year"] == 81.83821428571427
    ends = {"battery": [2.0, 5.0, 8.0, 126.0], "grinding_mill": [14.0, 2.4, 28.5, 22.6]}
    assert A.ends_used(n) == ends
    record = {
        "study": "eh_study",
        "report": {"mc_lole_h": cert["lole_h_per_year"]},
        R.ENGINE_KEY: R.ENGINE_REVISION,
        A.RECORD_KEY: ends,
    }
    assert not R.outdated(record, n)


def test_an_unreadable_note_of_the_ends_marks_the_study():
    from services.adequacy import assumed_ranges as A

    for note in ("x", ["battery"], {"battery": None}, {"no such class": [1]}):
        assert R.outdated({**_ranged(), A.RECORD_KEY: note}), note
    assert not R.outdated({**_ranged(), A.RECORD_KEY: None})


def test_a_study_that_only_a_changed_range_marks_says_so(open_project, monkeypatch):
    """UX (68): its cause is the assumed failure data; the calculation goes first where both changed."""
    import dataclasses

    from services.adequacy import assumed_ranges as A
    from services.adequacy import front_words as W

    rec = _ranged()
    battery = A.CLASSES["battery"]
    monkeypatch.setitem(
        A.CLASSES,
        "battery",
        dataclasses.replace(battery, range=A.Range(A.End(1.0, 5.0), battery.range.bad)),
    )
    field = study_state.corrected_since_field(rec)
    assert field["corrected_since_text"] == R.RANGE_TEXT
    told = W.describe_front({"status": "done", "result": {}, **field}, "eh_study", 0)
    assert told["out_of_date"] == (
        "Out of date: an app update changed the assumed failure data that this study used. Run the study again to "
        "refresh."
    )
    payload = {"verdict": "pass", "by_period": {"ALL": {}}}
    passed = {"sections": {"certification": {"payload": payload}}}
    older = {**rec, R.ENGINE_KEY: 3, "report": {**rec["report"], **passed}}
    assert R.cause_text(older) == R.CORRECTED_TEXT


def test_the_screens_know_the_text_of_a_changed_range():
    root = pathlib.Path(__file__).parents[2]
    ts = (root / "frontend/src/utils/correctedStudy.ts").read_text(encoding="utf-8")
    assert f"const RANGE_CAUSE = '{R.RANGE_TEXT}'" in ts


def test_the_energy_hub_study_is_the_only_reliability_record_a_project_keeps():
    """The others end with the process, so none can outlive an app update; one that is kept needs a mark too."""
    from services.project_context import RESULT_STATE_KEYS, STUDY_KEYS

    assert "mc" in STUDY_KEYS
    assert set(STUDY_KEYS) & set(RESULT_STATE_KEYS) == set()
    assert "eh_study_record" in RESULT_STATE_KEYS


def test_a_network_that_proves_the_calculation_right_leaves_the_range_as_the_cause(
    open_project, monkeypatch
):
    """A study from before revision 2 on hourly steps and whole MW: only its changed range can matter."""
    import dataclasses

    from services.adequacy import assumed_ranges as A

    old = {**_ranged(), R.ENGINE_KEY: 1}
    battery = A.CLASSES["battery"]
    changed = dataclasses.replace(
        battery, range=A.Range(A.End(1.0, 5.0), battery.range.bad)
    )
    monkeypatch.setitem(A.CLASSES, "battery", changed)
    ctx = types.SimpleNamespace(network=_net(), storage_dir=None)
    monkeypatch.setattr(study_state, "_inputs_moved", lambda *_: False)
    field = study_state.corrected_since_field(old, ctx=ctx)
    assert field["corrected_since_text"] == R.RANGE_TEXT
    monkeypatch.setattr(study_state, "_inputs_moved", lambda *_: True)
    field = study_state.corrected_since_field(old, ctx=ctx)
    assert field["corrected_since_text"] == R.CORRECTED_TEXT


@pytest.mark.parametrize("moved", [False, True])
def test_the_battery_sentence_stands_beside_every_other_cause(monkeypatch, moved):
    """It is about the batteries as they are now, so a network that has moved on keeps it."""
    from types import SimpleNamespace

    monkeypatch.setattr(study_state, "_inputs_moved", lambda *_: moved)
    sections = {
        "certification": {
            "payload": {"verdict": "pass", "by_period": {"2030": {}, "2035": {}}}
        }
    }
    staged = _record(report={"mc_lole_h": 1.0, "sections": sections}, **{R.ENGINE_KEY: 5})  # fmt: skip
    for net, said in ((_battery_net(), f" {R.BATTERY_TEXT}"), (_net(), "")):
        ctx = SimpleNamespace(network=net)
        field = study_state.corrected_since_field(staged, ctx=ctx)
        assert field["corrected_since_text"] == (
            f"{R.CORRECTED_TEXT} {R.STAGES_TEXT}{said}"
        )


def test_a_study_whose_table_took_plants_at_their_average_is_marked():
    """More than eight plants with an hourly availability (E4-56)."""
    # Of a plan without stages, which revision 24 never marks.
    report = {"mc_lole_h": 1.0, "period_basis": "single_period"}
    old = _record(report=report, **{R.ENGINE_KEY: 7})
    n = _net()
    for i in range(9):
        assert not R.outdated(old, n), i
        n.add("Generator", f"farm{i}", bus=n.generators.bus.iloc[0], carrier="wind", p_nom=10.0,
              outage_rate_value=0.05, outage_rate_basis="FOR", mttr_hours=50.0,
              p_max_pu=[0.2 + 0.6 * (h % 2) for h in range(len(n.snapshots))])  # fmt: skip
    assert R.outdated(old, n)
    assert not R.outdated({**old, R.ENGINE_KEY: 8}, n)
    # A fleet that cannot be read is in doubt, so it is marked; without a network at hand nothing shows that the study
    # had no storage (revision 10).
    assert R.outdated(old, None)
    n = _net()
    n.generators["outage_rate_value"] = 7.0
    assert R._table_averaged(n)


@pytest.mark.parametrize("made_with, old", [(None, True), (12, True), (13, False)])
def test_an_older_study_whose_supply_misses_a_load_is_old(made_with, old):
    # Revision 13 (E4-38): the network behind a shut Link no longer feeds the load.
    n = _net()
    rec = _record(**{R.ENGINE_KEY: made_with})
    assert made_with is None or R.outdated(rec, n) is False
    n.add("Bus", "far", carrier="AC")
    n.add("Link", "shut", bus0="far", bus1="b", p_nom=20.0, p_max_pu=0.0, carrier="AC")
    n.generators.loc[n.generators.index[0], "bus"] = "far"
    assert R.outdated(rec, n) is old


def _two_imports(second=10.0, **kw):
    n = _net()
    n.add(
        "Link",
        "imp",
        bus0="c",
        bus1="b",
        p_nom=30.0,
        carrier="AC",
        eh_role="grid_import",
    )
    n.add("Link", "imp2", bus0="c", bus1="b", p_nom=second, carrier="AC",
          eh_role="grid_import", **kw)  # fmt: skip
    return n


@pytest.mark.parametrize(
    "net, marked",
    [
        (lambda: None, True),
        (lambda: object(), True),
        (lambda: _two_imports(p_max_pu=0.5), True),
        (lambda: _two_imports(), True),  # alike but for size: a failure leaves 30 or 10
        (lambda: _two_imports(second=30.0, p_max_pu=0.5), False),  # equal sizes
    ],
)
def test_an_older_weak_grid_study_with_imports_of_different_size_is_old(net, marked):
    # Revision 18: the cap is shared by size.
    assert R._cap_shared_evenly({"archetype": "weak_flexible"}, net()) is marked


def test_only_a_weak_grid_study_before_revision_18_is_marked_for_the_cap():
    n = _two_imports(p_max_pu=0.5)
    weak = {"archetype": "weak_flexible"}
    assert R.outdated(_record(report=weak, **{R.ENGINE_KEY: 17}), n)
    assert not R.outdated(_record(report=weak, **{R.ENGINE_KEY: 18}), n)
    strong = {"archetype": "strong_grid"}
    assert not R.outdated(_record(report=strong, **{R.ENGINE_KEY: 17}), n)


@pytest.mark.parametrize("made_with, old", [(None, True), (18, True), (19, False)])
def test_an_older_study_with_a_set_that_has_to_start_is_old(made_with, old):
    # Revision 19 (E4-40): a generator with a fuel may fail to start.
    n = _net()
    rec = _record(**{R.ENGINE_KEY: made_with})
    n.generators.loc["g", "carrier"] = "diesel"
    assert R.outdated(rec, n) is old
    n.generators["start_failure_rate"] = 0.0
    assert R.outdated(rec, n) is False


def test_a_pass_from_before_a_branch_counted_is_marked_where_one_can_fail():
    """E4-13: only a pass can be lost, and only where a branch inside the site has outage data."""

    def said(verdict):
        cert = {"certification": {"payload": {"verdict": verdict}}}
        return _record(report={"mc_lole_h": 1.0, "sections": cert}, **{R.ENGINE_KEY: 19})  # fmt: skip

    n = _net()
    n.add("Line", "cable", bus0="b", bus1="c", s_nom=9.0, x=0.1)
    assert not R.outdated(said("pass"), n)
    n.lines["outage_rate_value"], n.lines["outage_rate_basis"] = 0.01, "FOR"
    assert R.outdated(said("pass"), n)
    assert R.outdated(said("pass"), None)
    assert not R.outdated(said("fail"), n)
    assert not R.outdated({**said("pass"), R.ENGINE_KEY: 20}, n)
