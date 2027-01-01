"""ALT-04: "where does this number come from?" on a template project.

The live test asked the assistant for the source of a template's fault level
and of its fuel prices. `why_this_number` answered `why_target_unknown`
("records no provenance"), and the assistant then said it saw no source, or
that the user had entered the values. The project's template marker holds
the answer: a ledger row for some fields (source, note) and one provenance
line for the whole template. The tool now returns that when the provenance
graph has no record, and says what it cannot know.
"""

from __future__ import annotations

import json

import pytest
from fastapi import HTTPException

from services import chat_tools, template_marker

MARKER = {
    "id": "eh_datacenter",
    "name": "Data Center Energy Hub",
    "provenance": "synthetic illustrative data; replace with project data before any decision",
    "ledger": [
        {
            "component": "Generator",
            "entity": "{gen}",
            "field": "marginal_cost",
            "label": "Fuel cost",
            "note": "assumed: public catalogue range",
            "source": "assumed",
            "unit": "EUR/MWh",
            "value": None,
            "section": "prices",
            "panel": None,
            "item": "fuel",
        },
        {
            "component": None,
            "entity": None,
            "field": "target_lole_h",
            "label": "Reliability goal",
            "note": "assumed",
            "source": "assumed",
            "unit": "h/yr",
            "value": 3.0,
        },
    ],
}


@pytest.fixture
def template_project(client, api_project, bound_ctx, seeded_identity):
    """A real project with a template marker, bound as a chat turn binds it."""
    name = api_project("tplsrc")
    with bound_ctx(client) as ctx:
        chat_tools.set_acting_user(seeded_identity["user_id"])
        try:
            gen = str(ctx.network.generators.index[0])
            marker = json.loads(json.dumps(MARKER).replace("{gen}", gen))
            marker["ledger"][0]["value"] = float(
                ctx.network.generators.at[gen, "marginal_cost"]
            )
            directory = chat_tools._authorized_project(name).directory
            template_marker.own_path(directory).write_text(json.dumps(marker))
            yield ctx, gen
        finally:
            chat_tools.set_acting_user(None)


def _why(gen, field):
    return chat_tools.DISPATCHERS["why_this_number"](
        component="Generator", name=gen, field=field
    )


def test_a_field_with_a_ledger_row_answers_with_its_source_and_note(template_project):
    _ctx, gen = template_project
    out = _why(gen, "marginal_cost")

    assert out["outcome"] == {
        "state": "template_source",
        "complete": False,
        "steps_total": 0,
    }
    assert out["target"] == {
        "component": "Generator",
        "name": gen,
        "field": "marginal_cost",
    }
    assert out["template"] == {"id": "eh_datacenter", "name": "Data Center Energy Hub"}
    assert out["provenance"] == MARKER["provenance"]
    row = out["ledger_row"]
    assert (row["label"], row["source"], row["note"]) == (
        "Fuel cost",
        "assumed",
        "assumed: public catalogue range",
    )
    assert row["matches_current_value"] is True
    assert (
        "no record of how" in out["message"]
        and "Data Center Energy Hub" in out["message"]
    )
    assert out["steps"] == []


def test_an_edited_value_no_longer_matches_its_ledger_row(template_project):
    ctx, gen = template_project
    ctx.network.generators.at[gen, "marginal_cost"] += 7.0

    out = _why(gen, "marginal_cost")

    assert out["ledger_row"]["matches_current_value"] is False
    assert "differs from the template's" in out["message"]


def test_a_field_without_a_ledger_row_answers_with_the_template_line_only(
    template_project,
):
    _ctx, gen = template_project
    out = _why(gen, "efficiency")

    assert out["ledger_row"] is None
    assert out["provenance"] == MARKER["provenance"]
    assert "may have been edited since" in out["message"]


def _rewrite(**changes):
    """Replace parts of the bound project's marker, as an imported one may."""
    ctx = chat_tools.PyPSAService.get_active_context()
    path = template_marker.own_path(
        chat_tools._authorized_project(ctx.loaded_project).directory
    )
    path.write_text(json.dumps({**json.loads(path.read_text()), **changes}))


def _row(gen, field, **values):
    return {"component": "Generator", "entity": gen, "field": field, **values}


@pytest.mark.parametrize("field, value", [("carrier", 5.0), ("marginal_cost", 10**400)])
def test_values_that_cannot_be_compared_give_no_comparison(
    template_project, field, value
):
    _ctx, gen = template_project
    _rewrite(ledger=[_row(gen, field, value=value)])

    row = _why(gen, field)["ledger_row"]

    assert "matches_current_value" not in row
    assert row["value"] == (None if value == 10**400 else value)


@pytest.mark.parametrize("ledger", [5, "rows", {"a": 1}])
def test_a_ledger_that_is_no_list_counts_as_empty(template_project, ledger):
    _ctx, gen = template_project
    _rewrite(ledger=ledger)

    assert _why(gen, "marginal_cost")["ledger_row"] is None


def test_the_fields_of_the_marker_are_given_only_as_short_text(template_project):
    _ctx, gen = template_project
    long = "x" * 100_000
    _rewrite(
        id=["a"],
        name=long,
        provenance={"b": 1},
        ledger=[
            _row(
                gen,
                "marginal_cost",
                label=long,
                unit=7,
                source=long,
                note=[long],
                value={"c": long},
            )
        ],
    )

    out = _why(gen, "marginal_cost")

    assert out["template"] == {"id": None, "name": "x" * 300}
    assert out["provenance"] is None
    assert out["ledger_row"] == {
        "label": "x" * 300,
        "unit": None,
        "source": "x" * 300,
        "note": None,
        "value": None,
    }
    assert len(json.dumps(out)) < 3000


def test_an_unknown_component_or_field_is_still_refused(template_project):
    _ctx, gen = template_project
    for name, field in (("no_such_unit", "marginal_cost"), (gen, "no_such_field")):
        with pytest.raises(HTTPException) as exc:
            _why(name, field)
        assert exc.value.detail["error_kind"] == "why_target_unknown"


def test_a_project_without_a_template_is_refused_as_before(
    client, api_project, bound_ctx, seeded_identity
):
    api_project("plain")
    with bound_ctx(client) as ctx:
        chat_tools.set_acting_user(seeded_identity["user_id"])
        try:
            with pytest.raises(HTTPException) as exc:
                _why(str(ctx.network.generators.index[0]), "marginal_cost")
        finally:
            chat_tools.set_acting_user(None)
    assert exc.value.detail["error_kind"] == "why_target_unknown"


def test_a_series_in_force_is_not_reported_as_the_template_value(template_project):
    ctx, gen = template_project
    ctx.network.generators_t["marginal_cost"][gen] = 999.0

    out = _why(gen, "marginal_cost")

    assert out["ledger_row"]["series_in_force"] is True
    assert "matches_current_value" not in out["ledger_row"]
    assert "time series is in force" in out["message"]
    assert "still equals" not in out["message"]
