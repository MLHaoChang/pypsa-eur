"""Advice about import-preview gaps under the evidence contract (project-io 05 S3; GK B R4, R7).

A checked turn reads the preview with `read_import_preview`; each row it cites is an
observed block bound to the stored preview's bytes, and the advice is an
interpretation over those blocks through the existing gate (no new block kind).
"""

from __future__ import annotations

import json

import pytest

from services import assurance_records
from services import model_import_previews as previews
from tests import test_model_import as _mi
from tests.assurance_acceptance.support import (
    approval,
    public_text,
    text_turn,
    tool_turn,
)
from tests.test_answer_assurance import checked  # noqa: F401
from tests.test_model_import import _preview

fake = _mi.fake

SUGGEST = ("m.fake", b"suggest")
ADVICE = "The relay row is a protection device the importer leaves out; a study of protection needs it added by hand."
PASS = '{"version":1,"verdict":"pass","claim_ids":["advice"]}'


def _draft(entity="unmapped-1", metric="unmapped", text=ADVICE):
    return json.dumps(
        {
            "schema_version": 1,
            "blocks": [
                {
                    "id": "row",
                    "kind": "observed",
                    "entity_id": entity,
                    "metric": metric,
                    "value": 1,
                    "unit": "row",
                    "source": {"tool_use_id": "read-load", "path": f"/rows/{entity}"},
                }
            ],
            "interpretations": [{"id": "advice", "text": text, "block_ids": ["row"]}],
        }
    )


@pytest.fixture
def sha(client, fake):
    return _preview(client, SUGGEST).json()["sha256"]


@pytest.fixture
def reviewed(monkeypatch):
    monkeypatch.setenv("PYPSA_GUI_ANSWER_REVIEW_MODE", "required")


def _turn(checked, sha, draft):  # noqa: F811
    return checked.run(
        [
            tool_turn("read_import_preview", {"sha256": sha}),
            text_turn(draft),
            text_turn(PASS),
        ],
        message="Ask the assistant about these gaps",
    )


def test_advice_citing_a_real_row_publishes_as_an_interpretation(
    checked,  # noqa: F811
    sha,
    reviewed,
):  # noqa: F811
    frames = _turn(checked, sha, _draft())
    answer = approval(frames)
    assert answer["verdict"] == "passed", answer["receipt"].get("limitations")
    assert answer["receipt"]["reviewer_status"] == "passed"
    text = public_text(frames)
    assert (
        "Import preview row unmapped-1 (unmapped): source_item Relay R1; reason protection relays are not modelled."
        in text
    )
    assert "Reviewed interpretation: " + ADVICE in text
    assert "nothing was accepted or applied" in text
    [evidence_id] = answer["receipt"]["evidence_ids"]
    record = assurance_records.evidence(assurance_records.actor_id(), evidence_id)
    assert record["scope"] == {
        "kind": "import_preview",
        "sha256": sha,
        "returned": record["scope"]["returned"],
        "total_count": record["scope"]["total_count"],
    }
    assert {
        "path": "/rows/unmapped-1",
        "entity_id": "unmapped-1",
        "metric": "unmapped",
        "value": 1,
        "unit": "row",
    } in record["facts"]


def test_advice_citing_a_row_that_does_not_exist_is_limited(checked, sha, reviewed):  # noqa: F811
    frames = _turn(checked, sha, _draft(entity="unmapped-9"))
    answer = approval(frames)
    assert answer["verdict"] == "limited"
    assert ADVICE not in public_text(frames)


def test_advice_naming_a_value_with_no_row_is_limited(checked, sha, reviewed):  # noqa: F811
    frames = _turn(
        checked, sha, _draft(text="Set its minimum stable level to 0.4 per unit.")
    )
    answer = approval(frames)
    assert answer["verdict"] == "limited"
    assert answer["receipt"]["reviewer_status"] == "withheld_invalid_draft"
    assert "0.4 per unit" not in public_text(frames)


# R4: a re-preview that overwrites the sha with other content: the old record is unavailable.
def test_an_overwritten_preview_no_longer_stands_behind_the_old_record(
    checked,  # noqa: F811
    sha,
    reviewed,
    seeded_identity,  # noqa: F811
):
    [evidence_id] = approval(_turn(checked, sha, _draft()))["receipt"]["evidence_ids"]
    owner = assurance_records.actor_id()
    assert assurance_records.evidence(owner, evidence_id)
    stored, _ = previews.load(seeded_identity["user_id"], sha)
    stored["unmapped"][0]["reason"] = "another importer version"
    previews.save(seeded_identity["user_id"], stored)
    with pytest.raises(Exception) as err:
        assurance_records.evidence(owner, evidence_id)
    assert getattr(err.value, "detail", {}).get("error_kind") == "evidence_unavailable"


def test_an_unknown_preview_captures_nothing(checked, fake, reviewed):  # noqa: F811
    frames = _turn(checked, "f" * 64, _draft())
    answer = approval(frames)
    assert answer is None or answer["verdict"] != "passed"
    assert ADVICE not in public_text(frames)
