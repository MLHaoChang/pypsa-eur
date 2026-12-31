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
