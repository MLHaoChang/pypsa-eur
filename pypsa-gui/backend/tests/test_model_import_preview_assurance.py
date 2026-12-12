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


def _captured(seeded_identity, sha):
    owner = assurance_records.actor_id()
    stored, digest = previews.load(seeded_identity["user_id"], sha)
    view = previews.view(stored)
    record = assurance_records.capture_import_preview(
        owner, {"sha256": sha}, view, digest
    )
    return owner, view, digest, record


# The whole captured record, warnings included.
def test_the_captured_record_is_exactly_the_rows_read(sha, seeded_identity):
    import time

    owner, view, digest, record = _captured(seeded_identity, sha)
    as_of = record["validity"]["as_of"]
    assert abs(as_of - time.time()) < 60
    assert record["expires_at"] == pytest.approx(
        as_of + assurance_records.RETENTION_SECONDS, abs=5
    )
    ids = [row["row_id"] for row in view["rows"]]
    assert record == {
        "version": 1,
        "record_kind": "evidence",
        "evidence_id": record["evidence_id"],
        "owner_id": owner,
        "project_id": None,
        "org_id": None,
        "source_kind": "import_preview",
        "adapter_version": "import-preview/1",
        "scope": {
            "kind": "import_preview",
            "sha256": sha,
            "returned": len(ids),
            "total_count": view["rows_total"],
        },
        "facts": [
            {
                "path": f"/rows/{row['row_id']}",
                "entity_id": row["row_id"],
                "metric": row["section"],
                "value": 1,
                "unit": "row",
            }
            for row in view["rows"]
        ],
        "rows": {row["row_id"]: row for row in view["rows"]},
        "source_sha256": digest,
        "validity": {
            "outcome": "completed",
            "as_of": as_of,
            "coverage": "preview_rows",
            "warnings": [
                "Rows as the importer read the user's files; not a checked network value."
            ],
        },
        "expires_at": record["expires_at"],
    }
    assert ids[:2] == ["unmapped-1", "unmapped-2"] and len(ids) >= 6
    assert assurance_records.evidence(owner, record["evidence_id"]) == record


@pytest.mark.parametrize("part", ["facts", "rows"])
def test_a_record_whose_facts_or_rows_disagree_is_unavailable(
    sha, seeded_identity, part
):
    import copy
    import uuid

    owner, _, _, record = _captured(seeded_identity, sha)
    forged = copy.deepcopy(record)
    forged["evidence_id"] = str(uuid.uuid4())
    if part == "facts":
        forged["facts"] = forged["facts"][:-1]
    else:
        forged["rows"]["unmapped-1"]["reason"] = "another reason"
    assurance_records.save(forged, forged["evidence_id"])
    with pytest.raises(Exception) as err:
        assurance_records.evidence(owner, forged["evidence_id"])
    assert getattr(err.value, "detail", {}).get("error_kind") == "evidence_unavailable"


def _gate(seeded_identity):
    from types import SimpleNamespace

    from harness import assurance

    session = SimpleNamespace(
        owner_user_id=str(seeded_identity["user_id"]), usage_acc={}
    )
    return assurance.Turn(session, SimpleNamespace(project_uuid=None))


@pytest.mark.parametrize(
    "args, scoped",
    [
        (["a" * 64], False),
        (["sha256"], False),
        ({"sha256": "a" * 64, "page": 2}, False),
        ({"sha256": "A" * 64}, False),
        ({"sha256": "a" * 64}, True),
    ],
    ids=["not-a-dict", "a-list-of-the-key", "extra-key", "bad-sha", "scoped-turn"],
)
def test_the_guard_refuses_a_call_that_is_not_one_plain_sha(
    seeded_identity, args, scoped
):
    gate = _gate(seeded_identity)
    if scoped:
        gate.request_scope = {"kind": "component_profile"}
    assert gate.tool_guard("read_import_preview", args) is False
    assert gate.preview_digests == {}


def test_the_guard_takes_one_plain_sha_and_notes_its_digest(sha, seeded_identity):
    gate = _gate(seeded_identity)
    _, digest = previews.load(seeded_identity["user_id"], sha)
    assert gate.tool_guard("read_import_preview", {"sha256": sha}) is True
    assert list(gate.preview_digests.values()) == [[digest]]


def test_a_capture_with_no_guarded_read_records_nothing(sha, seeded_identity):
    gate = _gate(seeded_identity)
    stored, _ = previews.load(seeded_identity["user_id"], sha)
    gate.capture("read_import_preview", {"sha256": sha}, previews.view(stored), "t1")
    assert gate.sources == {}


# A row's empty field is left out of the quoted row, never written as "None".
def test_a_row_with_an_empty_field_quotes_only_its_values(
    checked,  # noqa: F811
    sha,
    reviewed,
):
    frames = _turn(checked, sha, _draft(entity="suggestion-2", metric="suggestion"))
    assert approval(frames)["verdict"] == "passed"
    [line] = [
        part
        for part in public_text(frames).splitlines()
        if "Import preview row suggestion-2" in part
    ]
    assert "target G2; parameter ramp limit; proposed 0.2;" in line
    assert "current" not in line and "None" not in line


@pytest.mark.parametrize(
    "case",
    [
        "no-pending",
        "result-not-a-dict",
        "other-digest",
        "unknown-sha",
        "result-differs",
    ],
)
def test_a_capture_that_is_not_the_stored_rows_records_nothing(
    sha, seeded_identity, case
):
    owner = assurance_records.actor_id()
    stored, digest = previews.load(seeded_identity["user_id"], sha)
    view = previews.view(stored)
    args, result, pending = {"sha256": sha}, view, digest
    if case == "no-pending":
        pending = None
    elif case == "result-not-a-dict":
        result = list(view["rows"])
    elif case == "other-digest":
        pending = "0" * 64
    elif case == "unknown-sha":
        args = {"sha256": "f" * 64}
    else:
        result = {**view, "rows_total": view["rows_total"] + 1}
    assert (
        assurance_records.capture_import_preview(owner, args, result, pending) is None
    )


def test_a_preview_with_no_rows_captures_nothing(seeded_identity):
    empty = "9" * 64
    previews.save(seeded_identity["user_id"], {"sha256": empty, "files": ["m.fake"]})
    stored, digest = previews.load(seeded_identity["user_id"], empty)
    view = previews.view(stored)
    assert view["rows"] == []
    owner = assurance_records.actor_id()
    assert (
        assurance_records.capture_import_preview(owner, {"sha256": empty}, view, digest)
        is None
    )


@pytest.mark.parametrize("change", ["gone", "same-rows-other-bytes"])
def test_a_record_whose_stored_preview_changed_is_unavailable(
    sha, seeded_identity, change
):
    import time

    owner, _, _, record = _captured(seeded_identity, sha)
    uid = seeded_identity["user_id"]
    if change == "gone":
        (previews.root() / str(uid) / f"{sha}.json").unlink()
    else:
        stored, _ = previews.load(uid, sha)
        previews.save(uid, stored, now=time.time() + 1)
        _, digest = previews.load(uid, sha)
        assert digest != record["source_sha256"]
        assert previews.view(stored)["rows"] == list(record["rows"].values())
    with pytest.raises(Exception) as err:
        assurance_records.evidence(owner, record["evidence_id"])
    assert getattr(err.value, "detail", {}).get("error_kind") == "evidence_unavailable"
