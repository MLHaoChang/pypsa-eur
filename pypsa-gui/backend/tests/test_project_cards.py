# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT

"""Project cards read only the small files behind the existing result view."""

import json
from dataclasses import replace
from itertools import product
from statistics import mean
from time import perf_counter

import pypsa
import pytest

from services import project_cards as cards
from services.integrated_design import contracts as C
from services.integrated_design import store, words
from services.site_scene.anchor import ANCHOR_FILE
from services.study_chain import record as R
from tests import test_integrated_design_contracts as made
from tests.test_integrated_design_store import _run


def _json(directory, filename, value):
    (directory / filename).write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def project(tmp_path):
    _json(tmp_path, "metadata.json", {"name": "A project"})
    return tmp_path


def _design(goal):
    if goal == C.REACHED:
        return made.result()
    if goal == C.NOT_REACHED:
        return made.result(made.rows(*[made.MISS] * 6), C.UNREACHABLE, 5)
    if goal == C.NOT_DECIDED:
        return made.result(made.rows(*[made.UNSURE] * 6), C.UNDECIDED, 5)
    no_goal = C.Goal(C.CAPEX)
    return made.result(
        made.rows(*[made.MISS] * 6, goal=no_goal), C.NO_GOAL, 0, goal=no_goal
    )


def _failed_design(label="Voltage"):
    result = made.result()
    check = C.Check(
        "voltage", label, C.FAIL, "below the limit", "load flow", made.CALC, assumed=()
    )
    compliance = made.compliance(result.upgrade.row.design, C.FAIL, checks=(check,))
    return replace(result, compliance=compliance)


def _stale(project, result=None):
    _run(project, result or made.result())
    store.record_step(
        project,
        "baseline",
        network_fingerprint="replacement",
        files={"campus.json": "f2"},
        pins={"outage_inputs": "p1"},
    )


@pytest.mark.parametrize("goal", [C.REACHED, C.NOT_REACHED, C.NOT_DECIDED, C.NO_GOAL])
def test_stored_goal_is_the_first_result_page_mark(project, goal):
    _run(project, _design(goal))
    design = store.read(project)
    view = words.view(design)
    result = cards.card(project)
    assert result.goal == view["answer"]["marks"][0]["id"] == goal
    assert result.calculated_at == view["stored_at"]
    assert result.validated == bool(view["answer"]["validated"])
    assert result.checks_failed == ()
    assert result.problem is None


def test_uncompared_result_qualifies_the_goal(project):
    _run(project)
    assert store.read(project).state == store.UNKNOWN
    result = cards.card(project)
    assert result.result == "not_compared"
    assert cards.chip(result) == {
        "kind": "reached",
        "text": "Goal reached at the last calculation",
    }


@pytest.mark.parametrize("stored", [False, True])
@pytest.mark.parametrize("attempt", [R.FAILED, R.RUNNING])
def test_latest_calculation_attempt_is_reflected_in_chip(project, stored, attempt):
    if stored:
        _run(project)
    previous = cards.card(project)
    store.mark_attempt(
        project,
        "baseline",
        attempt,
        reason="Solver stopped" if attempt == R.FAILED else None,
    )
    result = cards.card(project)
    assert (result.result, result.goal, result.calculated_at) == (
        previous.result,
        previous.goal,
        previous.calculated_at,
    )
    if attempt == R.FAILED:
        expected = {"kind": "attention", "text": "Last calculation failed"}
    elif stored:
        expected = {"kind": "reached", "text": "Goal reached at an earlier calculation"}
    else:
        expected = {"kind": "neutral", "text": "Calculation in progress"}
    assert cards.chip(result) == expected


def test_completed_retry_replaces_the_failed_attempt(project):
    _run(project)
    store.mark_attempt(project, "baseline", R.FAILED, reason="Solver stopped")
    assert cards.chip(cards.card(project))["text"] == "Last calculation failed"
    _run(project)
    assert cards.chip(cards.card(project)) == {
        "kind": "reached",
        "text": "Goal reached at the last calculation",
    }


@pytest.mark.parametrize(
    ("limit", "outcome", "fits", "qualifier"),
    [
        (C.BROKEN, C.UNREACHABLE, False, "a project rule is broken"),
        (
            C.NOT_JUDGED,
            C.UNDECIDED,
            None,
            "it is not known whether the project rules hold",
        ),
    ],
)
def test_goal_met_with_unconfirmed_project_rules_needs_attention(
    project, limit, outcome, fits, qualifier
):
    sets = made.limited(*[limit] * 6, ranges=[made.HIT] * 6)
    _run(
        project,
        made.result(
            up=made.upgrade(sets, outcome, 0, without_limits=0), limits=(made.ISLAND,)
        ),
    )
    design = store.read(project)
    assert design.result.upgrade.answer.fits() is fits
    result = cards.card(project)
    assert result.goal == words.view(design)["answer"]["marks"][0]["id"] == C.REACHED
    assert cards.chip(result) == {
        "kind": "attention",
        "text": f"Goal reached at the last calculation, but {qualifier}",
    }


def test_out_of_date_result_takes_priority_over_a_reached_goal(project):
    _stale(project)
    design = store.read(project)
    assert design.state == store.OUT_OF_DATE
    result = cards.card(project)
    assert result.goal == words.view(design)["answer"]["marks"][0]["id"] == C.REACHED
    assert result.result == "out_of_date"
    assert cards.chip(result) == {"kind": "attention", "text": "Out of date"}


def test_stored_failed_grid_check_is_named_instead_of_reached_goal(project):
    _run(project, _failed_design())
    result = cards.card(project)
    assert result.goal == C.REACHED
    assert result.checks_failed == ("Voltage",)
    assert not result.validated
    assert cards.chip(result) == {
        "kind": "attention",
        "text": "Grid check failed at the last calculation: Voltage",
    }


@pytest.mark.parametrize(
    ("state", "text"),
    [
        ("current", "Grid check failed: Voltage and 1 more"),
        (
            "not_compared",
            "Grid check failed at the last calculation: Voltage and 1 more",
        ),
        ("out_of_date", "Out of date"),
    ],
)
def test_multiple_failed_checks_have_the_correct_freshness(state, text):
    result = cards.Card(
        result=state, goal=C.REACHED, checks_failed=("Voltage", "Fault level")
    )
    assert cards.chip(result) == {"kind": "attention", "text": text}


def test_no_combination_can_overstate_the_goal():
    for state, goal, failed, validated, attempt, fits in product(
        ("none", "current", "not_compared", "out_of_date", "unreadable", "not_read"),
        (None, C.REACHED, C.NOT_REACHED, C.NOT_DECIDED, C.NO_GOAL),
        ((), ("Voltage",)),
        (False, True),
        (None, R.RUNNING, R.FAILED),
        (None, False, True),
    ):
        result = cards.Card(
            result=state,
            goal=goal,
            checks_failed=failed,
            validated=validated,
            attempt=attempt,
            answer_fits=fits,
        )
        chip = cards.chip(result)
        readable = state in ("current", "not_compared")
        mentions_goal = (
            goal == C.REACHED and not failed and readable and attempt != R.FAILED
        )
        assert chip["text"].startswith("Goal reached") == mentions_goal, result
        assert (chip["kind"] == "reached") == (mentions_goal and fits is True), result
        if state == "out_of_date":
            assert chip["text"] == "Out of date", result
        elif state == "unreadable":
            assert chip["text"] == "Result could not be read", result
        elif state != "not_read" and attempt == R.FAILED:
            assert chip == {"kind": "attention", "text": "Last calculation failed"}, (
                result
            )
        elif readable and failed:
            assert chip["text"].startswith("Grid check failed"), result
        if attempt is not None:
            assert "at the last calculation" not in chip["text"], result


def test_interrupted_metadata_is_never_called_not_calculated(project):
    (project / "metadata.json").write_text('{"study_chain":', encoding="utf-8")
    result = cards.card(project)
    assert result.result == "unreadable"
    assert result.goal is None and result.calculated_at is None
    assert "metadata.json" in result.problem
    assert cards.chip(result) == {
        "kind": "attention",
        "text": "Result could not be read",
    }


def test_design_saved_by_another_version_reports_its_problem(project):
    _run(project)
    path = project / "metadata.json"
    meta = json.loads(path.read_text())
    meta["study_chain"]["design"]["result"]["schema_version"] = 999
    _json(project, path.name, meta)
    result = cards.card(project)
    assert result.result == "unreadable"
    assert result.problem == store.STORED_BY_ANOTHER_VERSION
    assert result.goal is None
    assert cards.chip(result)["kind"] == "attention"


def test_missing_empty_and_existing_uncalculated_projects_are_distinct(
    project, tmp_path
):
    missing = cards.card(tmp_path / "missing")
    assert missing.result == "unreadable" and missing.problem
    assert cards.chip(missing)["kind"] == "attention"
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    empty = cards.card(empty_dir)
    assert empty.result == "none" and empty.problem
    normal = cards.card(project)
    assert normal.result == "none" and normal.problem is None
    assert cards.chip(normal) == {"kind": "neutral", "text": "Not calculated"}


def test_presence_of_a_legacy_file_or_advisory_flag_does_not_prove_a_result(project):
    _json(project, "metadata.json", {"has_results": True})
    (project / "results_state.pkl").write_bytes(b"this is not a readable result")
    result = cards.card(project)
    assert result.result == "none"
    assert result.goal is None


def test_kind_comes_from_recorded_template_not_project_or_network_name(project):
    _json(project, "metadata.json", {"name": "Port, Hamburg", "has_results": False})
    result = cards.card(project)
    assert result.template_id is None and result.kind is None
    assert result.place is None
    _json(project, "metadata.json", {"template_id": "eh_datacenter_staged"})
    result = cards.card(project)
    assert (result.template_id, result.kind) == (
        "eh_datacenter_staged",
        "Data Center Energy Hub (staged growth)",
    )


def test_classic_grid_kind_uses_template_exemption_catalogue(project):
    _json(project, "metadata.json", {"template_id": "3bus"})
    result = cards.card(project)
    assert result.kind == "Grid model"


def test_own_generic_site_marker_gives_the_kind_even_without_recorded_id(project):
    _json(
        project,
        "eh_template.json",
        {
            "id": "eh_site",
            "site_type": "industrial",
        },
    )
    result = cards.card(project)
    assert (result.template_id, result.kind) == ("eh_site", "Industrial plant")


def test_generic_site_kind_ignores_stale_marker_label(project):
    _json(
        project,
        "eh_template.json",
        {"id": "eh_site", "site_type": "industrial", "site_type_label": "Wrong label"},
    )
    assert cards.card(project).kind == "Industrial plant"


def test_generic_site_id_without_kind_uses_catalogue_fallback(project):
    _json(project, "eh_template.json", {"id": "eh_site"})
    assert cards.card(project).kind == "Other site"


def test_generic_site_kind_requires_matching_marker_id(project):
    _json(project, "metadata.json", {"template_id": "eh_site"})
    _json(
        project,
        "eh_template.json",
        {"id": "eh_h2_hub", "site_type": "industrial"},
    )
    assert cards.card(project).kind == "Other site"


def test_anchor_gives_coordinates_only_even_with_a_project_name(project):
    _json(project, "metadata.json", {"name": "Port, Hamburg"})
    anchor = {"lat": 53.55, "lng": 9.99, "source": "manual", "confirmed": False}
    _json(project, ANCHOR_FILE, {"version": 1, "revision": 1, "anchor": anchor})
    result = cards.card(project)
    assert (result.place, result.lat, result.lon, result.place_confirmed) == (
        None,
        53.55,
        9.99,
        False,
    )
    _json(
        project,
        ANCHOR_FILE,
        {"version": 1, "revision": 2, "anchor": {**anchor, "confirmed": True}},
    )
    assert cards.card(project).place_confirmed is True


def test_broken_anchor_or_marker_reports_the_problem_without_losing_a_result(project):
    _run(project)
    _json(
        project,
        ANCHOR_FILE,
        {"version": 1, "revision": 1, "anchor": {"lat": "unknown", "lng": 9.99}},
    )
    (project / "eh_template.json").write_text("{", encoding="utf-8")
    result = cards.card(project)
    assert result.lat is None and result.lon is None and not result.place_confirmed
    assert "coordinates" in result.problem and "template" in result.problem
    assert result.result == "not_compared" and result.goal == C.REACHED


def test_untrusted_names_are_single_line_and_at_most_eighty_characters(project):
    label = "Voltage\n" + "a" * 120 + "\r\nextra"
    _run(project, _failed_design(label))
    path = project / "metadata.json"
    meta = json.loads(path.read_text())
    _json(project, path.name, {**meta, "template_id": label})
    result = cards.card(project)
    assert result.kind is None
    for name in (result.template_id, *result.checks_failed):
        assert name.startswith("Voltage") and "\n" not in name and "\r" not in name
        assert len(name) <= 80
    label = result.checks_failed[0]
    assert (
        cards.chip(result)["text"]
        == f"Grid check failed at the last calculation: {label}"
    )


def test_budget_never_reads_remaining_projects_or_calls_them_uncalculated(
    project, monkeypatch
):
    first, second, third = [project / str(i) for i in range(3)]
    clock = iter([10.0, 10.0, 11.0, 11.1])
    monkeypatch.setattr(cards, "monotonic", lambda: next(clock))
    read = []

    def fake_card(path):
        read.append(path)
        return cards.Card(result="none")

    monkeypatch.setattr(cards, "card", fake_card)
    page = cards.cards(iter((first, second, third)), budget_s=1.0)
    assert list(page) == [first, second, third] and read == [first]
    assert page[first].result == "none"
    for path in (second, third):
        assert page[path].result == "not_read" and page[path].problem
        assert cards.chip(page[path]) == {"kind": "neutral", "text": "Result not read"}


def test_a_hundred_stored_results_are_fast_and_leave_files_untouched(
    project, monkeypatch
):
    _run(project)
    metadata = (project / "metadata.json").read_bytes()
    directories = [project / str(i) for i in range(100)]
    for directory in directories:
        directory.mkdir()
        (directory / "metadata.json").write_bytes(metadata)
        (directory / "network.nc").write_bytes(b"must not be opened")

    def snapshot():
        return {
            path: (path.stat().st_mtime_ns, path.read_bytes())
            for directory in directories
            for path in directory.iterdir()
        }

    def no_network(*args, **kwargs):
        pytest.fail("project cards must not instantiate a network")

    monkeypatch.setattr(pypsa, "Network", no_network)
    before, timings = snapshot(), []
    for _ in range(3):
        start = perf_counter()
        page = cards.cards(directories, budget_s=5.0)
        timings.append(perf_counter() - start)
        assert len(page) == 100
        assert all(result.result == "not_compared" for result in page.values())
    assert mean(timings) < 5.0, timings
    assert snapshot() == before


@pytest.mark.parametrize(
    ("dispatch", "outcome", "goal"),
    [
        (C.NOT_SERVED, C.UNREACHABLE, C.NOT_REACHED),
        (C.NOT_SOLVED, C.UNDECIDED, C.NOT_DECIDED),
    ],
)
def test_result_page_dispatch_override_is_used(project, dispatch, outcome, goal):
    simulated = made.rows(
        *[made.HIT] * 6, dispatch=dispatch, dispatch_reason="no firm supply"
    )
    _run(
        project,
        made.result(
            simulated, outcome, 0, up=made.upgrade(simulated, outcome, 0, confirm=False)
        ),
    )
    design = store.read(project)
    assert design.result.upgrade.answer.goal_state == C.REACHED
    assert (
        cards.card(project).goal
        == words.view(design)["answer"]["marks"][0]["id"]
        == goal
    )


def test_time_uses_the_normalized_result_view_and_validated_mark(project):
    _run(project, made.valid())
    path = project / "metadata.json"
    data = json.loads(path.read_text())
    data["study_chain"]["design"]["stored_at"] = "2026-12-31\n11:32:14+0100"
    _json(project, path.name, data)
    result = cards.card(project)
    assert result.calculated_at == "2026-12-31T11:32:14+01:00"
    assert result.validated


def test_confirmed_zero_coordinates_are_a_real_place(project):
    anchor = {"lat": 0, "lng": 0, "source": "manual", "confirmed": True}
    _json(project, ANCHOR_FILE, {"version": 1, "revision": 0, "anchor": anchor})
    result = cards.card(project)
    assert (result.lat, result.lon, result.place_confirmed) == (0.0, 0.0, True)


def test_batch_keeps_projects_with_same_name_in_distinct_roots(project):
    first = project / "first" / "same name"
    second = project / "second" / "same name"
    for directory, tid in ((first, "eh_datacenter"), (second, "eh_microgrid")):
        directory.mkdir(parents=True)
        _json(directory, "metadata.json", {"template_id": tid})
    result = cards.cards([first, second])
    assert list(result) == [first, second]
    assert result[first].kind == "Data Center Energy Hub"
    assert result[second].kind == "Island Microgrid"
