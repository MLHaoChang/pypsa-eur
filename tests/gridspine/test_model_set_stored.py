"""
A frozen model set survives being stored (GC-04e): ``to_dict`` /
``from_dict`` round-trip it through JSON, and a stored copy whose frozen
data no longer hashes to what it states is refused, naming its id.
"""

import copy
import datetime
import json

import pytest

from gridspine.ingest.aggregate import freeze
from gridspine.schema.contracts import ContractError
from gridspine.schema.model_set import STORED_KEYS, from_dict, manifest, to_dict
from tests.gridspine.test_aggregate import plant as campus_spec

PARAMS = {"network": "abc123"}
T0 = datetime.datetime(2026, 12, 3, 9, 30, tzinfo=datetime.UTC)


@pytest.fixture(scope="module")
def stored():
    ms = freeze(campus_spec(), PARAMS, now=T0)
    return ms, json.loads(json.dumps(to_dict(ms)))


def test_a_stored_model_set_is_the_model_set(stored):
    ms, d = stored
    back = from_dict(d)
    assert list(d) == list(STORED_KEYS)
    assert d["created_utc"] == "2026-12-03T09:30:00+00:00"
    assert (back.model_set_id, back.data_hash, back.created_utc) == (
        ms.model_set_id,
        ms.data_hash,
        ms.created_utc,
    )
    assert dict(back.model_hashes) == dict(ms.model_hashes)
    assert (
        back.specs == ms.specs
        and back.params == PARAMS
        and back.unit_map == ms.unit_map
    )
    assert back.assumptions == ms.assumptions
    for variant in ("detailed", "aggregated"):
        assert manifest(back, variant) == manifest(ms, variant)


def test_a_detailed_only_model_set_round_trips():
    ms = freeze(campus_spec(), PARAMS, aggregated=False, now=T0)
    back = from_dict(json.loads(json.dumps(to_dict(ms))))
    assert back.model_hashes["aggregated"] is None and back.specs["aggregated"] is None
    assert manifest(back, "detailed") == manifest(ms, "detailed")


def _edited(d, path, value):
    d = copy.deepcopy(d)
    *head, last = path
    leaf = d
    for k in head:
        leaf = leaf[k]
    leaf[last] = value
    return d


@pytest.mark.parametrize(
    "path, value",
    [
        (("params", "network"), "abc124"),
        (("specs", "detailed", "campus", "name"), "OTHER"),
        (("specs", "aggregated", "campus", "name"), "OTHER"),
        (("model_set_id",), "ms-000000000000"),
        (("data_hash",), "0" * 64),
        (("model_hashes", "detailed"), "0" * 64),
        (("model_hashes", "aggregated"), "0" * 64),
        (("created_utc",), "2026-12-03T09:30:00.5+00:00"),
    ],
)
def test_a_stored_model_set_edited_after_the_freeze_is_refused(stored, path, value):
    _, d = stored
    edited = _edited(d, path, value)
    named = edited["model_set_id"]
    with pytest.raises(
        ContractError,
        match=rf"^stored model set '{named}' does not match its frozen data",
    ):
        from_dict(edited)


@pytest.mark.parametrize(
    "edit, message",
    [
        (
            lambda d: {k: v for k, v in d.items() if k != "unit_map"},
            r"^stored model set: expected the keys",
        ),
        (lambda d: {**d, "extra": 1}, r"^stored model set: expected the keys"),
        (lambda d: [d], r"^stored model set: expected the keys .*, got list$"),
        (
            lambda d: {**d, "specs": {"detailed": d["specs"]["detailed"]}},
            r"specs must hold the variants",
        ),
        (
            lambda d: {**d, "specs": ["detailed", "aggregated"]},
            r"specs must hold the variants",
        ),
        (
            lambda d: {**d, "created_utc": "yesterday"},
            r"created_utc 'yesterday' is not an ISO time",
        ),
        (
            lambda d: {**d, "created_utc": "2026-12-03T09:30:00"},
            r"created_utc '2026-12-03T09:30:00' has no time zone",
        ),
    ],
)
def test_a_stored_model_set_that_is_not_one_is_refused(stored, edit, message):
    with pytest.raises(ContractError, match=message):
        from_dict(edit(stored[1]))
