# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The campus file follows the latest solve at each run (GridSpine coherence 02,
``services.campus_follow``): the record and its hostile forms, the backup, an
edit that lands in between, the sentences, and the run's results against a
fresh draft's.
"""

import json

import pandas as pd
import pytest
import yaml
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import campus_follow as cf
from services import campus_island_cuts as cic
from services import project_registry, project_write_gate, solve_capture
from tests import test_campus_electrical_service as _ces
from tests.test_campus_island_cuts import _campus, _ext_network, _resolve, ext_hub  # noqa: F401

user_and_db = _ces.user_and_db
SETTINGS = {"k": 1, "invest": False}


def file_of(project):
    return ce.campus_dir(project) / ce.CAMPUS_FILE


def record_of(project):
    return ce.campus_dir(project) / cf.RECORD_FILE


def edit(project, change):
    spec = yaml.safe_load(file_of(project).read_text())
    change(spec["campus"])
    ce.save_campus(project, yaml.safe_dump(spec, sort_keys=False))


def size(mw):
    typed = {"p_mw": {"value": mw, "source": "datasheet"}, "s_mva": {"value": 1.2 * mw, "source": "datasheet"}}
    return lambda c: c["units"]["BESS"].update(typed)


def plan(project):
    return cf.plan(project, ce._network(project))


def texts(p, kind):
    return [x["text"] for x in p.lines if x["kind"] == kind]


# ── the record ──────────────────────────────────────────────────────────────


def test_a_draft_records_what_it_wrote_and_an_edit_does_not(ext_hub):  # noqa: F811
    drafted = _campus(ext_hub)
    assert cf.read_record(ext_hub) == (drafted, False)
    edit(ext_hub, size(12.0))
    assert cf.read_record(ext_hub) == (drafted, False)


DEEP = "[" * 20 + "]" * 20


@pytest.mark.parametrize("text", [
    "not json", "[]", "{}", '{"campus": []}', '{"campus": {"pcc": 1}}', '{"campus": {"pcc": {"bus": {}}}}',
    '{"campus": {"pcc": {}, "units": []}}', '{"campus": {"pcc": {}, "units": {"A": 1}}}',
    '{"campus": {"pcc": {}, "units": {"A": {"pypsa_name": ["x"]}}}}',
    '{"campus": {"pcc": {}, "units": {"A": {"island": 3}}}}',
    '{"campus": {"pcc": {}, "x": %s}}' % DEEP, "[" * 200_000,
])  # fmt: skip
def test_a_record_that_is_no_campus_counts_as_none_and_the_run_says_so(ext_hub, text):  # noqa: F811
    record_of(ext_hub).write_text(text)
    assert cf.read_record(ext_hub) == (None, True)
    _resolve(ext_hub, bess=20.0)
    p = plan(ext_hub)
    assert p.spec["campus"]["units"]["BESS"]["p_mw"]["value"] == pytest.approx(20.0)
    assert "could not be read" in texts(p, "no_record")[0]


def test_an_oversized_record_is_not_read(ext_hub, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cf, "MAX_RECORD_BYTES", record_of(ext_hub).stat().st_size)
    assert cf.read_record(ext_hub)[1] is False
    monkeypatch.setattr(cf, "MAX_RECORD_BYTES", record_of(ext_hub).stat().st_size - 1)
    assert cf.read_record(ext_hub) == (None, True)


def test_the_file_before_its_first_update_is_kept_once(ext_hub):  # noqa: F811
    backup = ce.campus_dir(ext_hub) / cf.BACKUP_FILE
    record_of(ext_hub).unlink()
    before = file_of(ext_hub).read_text()
    _resolve(ext_hub, bess=20.0)
    p = plan(ext_hub)
    assert "saved before the app recorded" in texts(p, "no_record")[0] and cf.BACKUP_FILE in texts(p, "no_record")[0]
    assert cf.write(ext_hub, p) and backup.read_text() == before
    record_of(ext_hub).unlink()
    _resolve(ext_hub, bess=30.0)
    assert cf.write(ext_hub, plan(ext_hub)) and backup.read_text() == before


def test_an_update_with_a_record_makes_no_backup(ext_hub):  # noqa: F811
    _resolve(ext_hub, bess=20.0)
    assert cf.write(ext_hub, plan(ext_hub))
    assert not (ce.campus_dir(ext_hub) / cf.BACKUP_FILE).exists()


# ── the write ───────────────────────────────────────────────────────────────


def test_an_edit_between_the_plan_and_the_write_wins(ext_hub):  # noqa: F811
    _resolve(ext_hub, bess=20.0)
    p, record = plan(ext_hub), record_of(ext_hub).read_text()
    edit(ext_hub, size(12.0))
    mine = file_of(ext_hub).read_text()
    assert cf.write(ext_hub, p) is False
    assert file_of(ext_hub).read_text() == mine and record_of(ext_hub).read_text() == record


def test_the_cuts_refresh_refuses_a_file_edited_meanwhile(ext_hub, monkeypatch):  # noqa: F811
    _resolve(ext_hub, bess=20.0)
    monkeypatch.setattr(cf, "write", lambda project, p: False)
    with pytest.raises(HTTPException) as exc:
        cic.refresh_ratings(ext_hub)
    assert exc.value.status_code == 409 and "edited meanwhile" in exc.value.detail


def test_a_changed_layout_asks_for_a_new_draft(ext_hub):  # noqa: F811
    (ce.campus_dir(ext_hub) / ce.LAYOUT_DRAFTED_FILE).write_text(json.dumps({"sha256": "0" * 64}))
    with pytest.raises(cf.FollowRefused, match="layout of the project changed.*Draft the campus file again"):
        plan(ext_hub)


# ── the sentences ───────────────────────────────────────────────────────────


def test_a_typed_rating_stays_and_the_difference_is_named(ext_hub):  # noqa: F811
    edit(ext_hub, size(12.0))
    _resolve(ext_hub, bess=20.0)
    p = plan(ext_hub)
    assert p.spec["campus"]["units"]["BESS"]["p_mw"] == {"value": 12.0, "source": "datasheet"}
    (text,) = texts(p, "kept")
    assert text.startswith("Your value is kept: “bess” is 12 MW in the campus file. The latest solve built 20 MW.")
    assert {"unit": "BESS", "field": "p_mw", "kept": 12.0, "solve": 20.0} in p.changes


def test_the_hours_above_a_typed_rating_are_named(ext_hub):  # noqa: F811
    edit(ext_hub, size(4.0))  # the solve runs it at 5 MW in every hour
    (text,) = texts(plan(ext_hub), "kept")
    assert "The solve runs “bess” above your 4 MW in" in text and "by up to 1 MW" in text


def test_a_normally_open_tie_is_named_in_words(ext_hub):  # noqa: F811
    def tie(p_max):
        n = _ext_network()
        n.add("Link", "tie_b", bus0="grid", bus1="mv", p_nom=30.0, p_max_pu=p_max, p_min_pu=0.0)
        n.export_to_netcdf(str(project_registry.project_dir(ext_hub) / "network.nc"))
        return plan(ext_hub)

    p = tie(0.0)
    assert texts(p, "left_open") == [
        "Left out of the campus file: the transformer “tie_b”, because it is normally open in the latest solve. The "
        "checks do not cover the site with it closed."
    ]
    assert p.text == p.old
    assert cf.write(ext_hub, tie(1.0))
    assert "transformer “tie_b”" in _campus_added(ext_hub)
    assert texts(tie(0.0), "counted_closed") == [
        "The transformer “tie_b” is normally open in the latest solve, but the checks count it as closed. Remove it "
        "from the campus file to check the site with it open."
    ]


def _campus_added(project):
    names = [t.get("pypsa_name") for t in _campus(project)["transformers"].values()]
    return [f"transformer “{x}”" for x in names]


@pytest.mark.parametrize("changes, words", [
    ([], None),
    ([{"unit": "BESS", "field": "p_mw", "kept": 20.0, "solve": 10.0}], None),
    ([{"unit": "BESS", "field": "p_mw", "from": 10.0, "to": 20.0}], None),
    ([{"unit": "BESS", "field": "p_mw", "kept": 12.0, "solve": 20.0}],
     "The checks used your size from the campus file: “BESS” is 12 MW, the latest solve built 20 MW. That can be why "
     "they still fail. To check what the solve built, enter its size there and run the grid checks again."),
])  # fmt: skip
def test_a_size_kept_below_the_solve_explains_a_failing_trial(changes, words):
    assert cf.kept_ratings(changes) == words


# ── a whole run ─────────────────────────────────────────────────────────────


def results(project):
    run = ce.campus_dir(project) / "run"
    return pd.read_csv(run / "campus_short_circuit.csv")


def test_a_run_after_a_new_solve_gives_the_redrafted_fault_levels(ext_hub):  # noqa: F811
    ce.run(ext_hub, SETTINGS)
    first = results(ext_hub)
    _resolve(ext_hub, bess=30.0, pv2=15.0)
    ce.run(ext_hub, SETTINGS)
    followed, file, state = results(ext_hub), _campus(ext_hub), ce.get_state(ext_hub)
    assert not followed.equals(first)
    assert state["stale"] is False
    assert {x["kind"] for x in state["campus_follow"]} >= {"added", "updated"}
    text = file_of(ext_hub).read_text()
    ce.run(ext_hub, SETTINGS)  # nothing left to follow
    assert file_of(ext_hub).read_text() == text and ce.get_state(ext_hub)["stale"] is False
    ce.draft(ext_hub, overwrite=True)
    assert _campus(ext_hub) == file
    ce.run(ext_hub, SETTINGS)
    pd.testing.assert_frame_equal(results(ext_hub), followed)


def test_a_requester_who_lost_edit_access_leaves_the_file_as_it_was(ext_hub):  # noqa: F811
    before, record = file_of(ext_hub).read_text(), record_of(ext_hub).read_text()
    _resolve(ext_hub, bess=20.0)

    def refuse():
        raise project_write_gate.RequesterViewOnly()

    with pytest.raises(project_write_gate.RequesterViewOnly):
        ce.run(ext_hub, SETTINGS, may_write=refuse)
    assert file_of(ext_hub).read_text() == before and record_of(ext_hub).read_text() == record


def test_an_edit_while_the_checks_run_stays_and_the_run_reads_out_of_date(ext_hub):  # noqa: F811
    _resolve(ext_hub, bess=20.0)
    ce.run(ext_hub, SETTINGS, may_write=lambda: edit(ext_hub, size(12.0)))
    state = ce.get_state(ext_hub)
    assert _campus(ext_hub)["units"]["BESS"]["p_mw"]["value"] == 12.0
    assert state["stale"] is True and state["campus_follow"][0]["kind"] == "moved"


def test_a_campus_file_behind_the_solve_is_refused_before_the_run(ext_hub):  # noqa: F811
    edit(ext_hub, lambda c: c["units"].pop("BESS"))
    with pytest.raises(HTTPException) as exc:
        ce.run(ext_hub, SETTINGS)
    assert exc.value.status_code == 422 and exc.value.detail["error_kind"] == "campus_file_behind"
    assert "“bess” (10 MW), but it was removed from the campus file" in exc.value.detail["message"]
    assert not (ce.campus_dir(ext_hub) / "run").exists()


def test_a_queued_solve_compares_the_campus_file_by_its_frequency_alone(ext_hub):  # noqa: F811
    d = project_registry.project_dir(ext_hub)
    before, hashes = solve_capture.sidecar_state(d), solve_capture.sidecar_hashes(d)
    edit(ext_hub, size(12.0))
    assert solve_capture.sidecar_hashes(d) != hashes and solve_capture.sidecar_state(d) == before
    edit(ext_hub, lambda c: c.update(f_hz=60))
    assert solve_capture.sidecar_state(d) != before


# ── wherever the run's verdicts are printed ─────────────────────────────────


KEPT = "Your value is kept: “bess” is 12 MW in the campus file. The latest solve built 20 MW."


@pytest.fixture
def ran(ext_hub):  # noqa: F811
    edit(ext_hub, size(12.0))
    _resolve(ext_hub, bess=20.0)
    ce.run(ext_hub, SETTINGS)
    return ext_hub


def test_the_lines_are_in_the_workbook_the_pack_and_the_report(ran):
    import pathlib
    from types import SimpleNamespace

    from models.report import Table
    from routers import reports
    from services.grid_compliance import sources
    from services.reports import chapters
    from services.results_workbook import views_grid

    run = SimpleNamespace(name="run", network=_ext_network(bess=20.0))
    for view in (views_grid._grid_code, views_grid._electrical_design):
        assert any(x.startswith(KEPT) for x in view(run, ran).notes)

    verdicts = Table(table_id="t", columns=["Verdict"], rows=[["pass"]], caption="c")
    first, lines = sources.judged_against_run(ran, [verdicts])
    assert first == verdicts and any(row[0].startswith(KEPT) for row in lines.rows)
    assert sources.judged_against_run(ran, []) == []  # no verdicts, nothing to print beside them

    project = SimpleNamespace(name=ran.name, org_id=ran.org_id, uuid=ran.id)
    d = pathlib.Path(project_registry.project_dir(ran))
    texts = reports._campus_file_lines(d, project)
    readiness = chapters.grid_readiness_payload({"rows": [], "campus_follow": texts})
    island = chapters.island_payload(
        {"report": {"tables": [{"id": chapters.ISLAND_TABLES[0], "columns": [], "rows": []}]}, "campus_follow": texts})
    for told in (chapters.grid_readiness_disclosures(readiness), chapters.island_disclosures(island)):
        assert any(x.startswith(f"Campus file — {KEPT}") for x in told)


@pytest.mark.parametrize("text", ["not json", "[]", '{"lines": 3}', '{"lines": [1, {"text": 2}, {"kind": "x"}]}'])
def test_sentences_that_cannot_be_read_are_none(ext_hub, text):  # noqa: F811
    assert cf.run_texts(ext_hub) == []
    run = ce.campus_dir(ext_hub) / "run"
    run.mkdir()
    (run / cf.NOTES_FILE).write_text(text)
    assert cf.run_texts(ext_hub) == []
